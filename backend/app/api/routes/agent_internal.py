"""Internal gateway used by the agent CLI.

Protected by a short-lived capability bound to user/session/run/attempt/
generation. These routes are deliberately excluded from the public OpenAPI
snapshot: the CLI is a local, trusted-by-capability caller, not a public API.
"""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.config import get_settings
from app.core.database import get_session
from app.llm.provider import ModelUnavailable
from app.models.access_token import AccessToken
from app.models.agent import AgentSession
from app.models.run import AgentRun
from app.runtime import store as runtime_store
from app.runtime.agent import capability as caps
from app.runtime.agent import mcp_execution, model, tools

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]
CapabilityHeader = Annotated[str | None, Header(alias="X-Agent-Capability")]


class ModelMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: str
    content: str = ""


class ModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[ModelMessage] = Field(min_length=1, max_length=40)
    tools: list[dict] = Field(default_factory=list, max_length=20)


class ToolInvoke(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    args: dict[str, Any] = Field(default_factory=dict)
    session_id: str | None = Field(default=None, max_length=36)
    invocation_id: str | None = Field(default=None, max_length=64)
    approval_id: str | None = Field(default=None, max_length=36)
    approved: bool = False
    args_digest: str | None = Field(default=None, max_length=64)


async def _capability(
    session: AsyncSession, token: str | None, *, writing: bool = False,
) -> tuple[caps.Capability, AgentRun, set[str] | None]:
    if not token:
        raise HTTPException(401, "Missing agent capability")
    try:
        claim = caps.verify(token)
    except caps.CapabilityError as exc:
        raise HTTPException(401, str(exc)) from exc
    if writing:
        # Token revocation and data deletion use the same user scope. Hold
        # this lock through the write and check the current actor afterward.
        await runtime_store.scope(session, claim.user_id)
    conditions = (
        AgentRun.id == claim.run_id,
        AgentRun.user_id == claim.user_id,
        AgentRun.session_id == claim.session_id,
        AgentRun.executor_kind == "agent",
        AgentRun.status == "running",
        AgentRun.attempts == claim.attempt,
        AgentRun.fencing_token == claim.fencing_token,
        AgentRun.lease_owner.is_not(None),
        AgentRun.lease_until > runtime_store.now_seconds(),
    )
    if writing:
        # Cancellation and lease takeover update this row. The predicate
        # and the write lock belong to the same database transaction.
        held = await session.execute(
            update(AgentRun).where(*conditions).values(fencing_token=AgentRun.fencing_token)
        )
        if held.rowcount != 1:
            raise HTTPException(409, "Capability no longer matches an active run")
    run = await session.scalar(
        select(AgentRun)
        .where(*conditions)
        .options(undefer(AgentRun.payload))
    )
    generation = await session.scalar(select(AgentSession.runtime_generation).where(
        AgentSession.id == claim.session_id,
        AgentSession.user_id == claim.user_id,
        AgentSession.status == "active",
    ))
    if run is None or generation != claim.runtime_generation:
        raise HTTPException(409, "Capability no longer matches an active run")
    try:
        await runtime_store.require_run_actor(session, run.user_id, run.actor_token_id)
    except runtime_store.RunAccessRevoked as exc:
        raise HTTPException(403, "Run permission was revoked") from exc
    deletion_epoch = await runtime_store.read_scope(session, run.user_id, runtime_store.DELETION)
    if run.input_epoch != deletion_epoch:
        raise HTTPException(409, "Run inputs were deleted")
    # A role narrows the tool set at the trusted gateway. The CLI cannot widen
    # it: both the model's offered tools and every invocation are intersected
    # with the frozen allowlist recorded in the run payload.
    role = (run.payload or {}).get("role") or {}
    allowed: set[str] | None = None
    if role:
        allowed = {
            name
            for name in (role.get("tool_allowlist") or [])
            if name in tools.TOOLS
        }
    return claim, run, allowed


async def _caller_scopes(session: AsyncSession, run: AgentRun) -> tuple[str, ...]:
    """Derive MCP caller scopes from the trusted run identity.

    A token-bound run is capped by that token's scopes. A token-less run is the
    local user acting as themselves (daemon/CLI session), so it keeps full scope
    over their own connectors. The model never supplies scopes.
    """

    if not run.actor_token_id:
        return ("read", "write", "manage")
    token = await session.get(AccessToken, run.actor_token_id)
    if token is None or not token.active:
        return ()
    return tuple(sorted({str(scope) for scope in (token.scopes or [])}))


@router.post("/internal/agent/model/complete")
async def complete(
    payload: ModelRequest,
    session: Session,
    capability: CapabilityHeader = None,
):
    claim, run, role_allowed = await _capability(session, capability)
    messages = [message.model_dump() for message in payload.messages]
    caller_scopes = await _caller_scopes(session, run)
    requested = {
        tool["name"] for tool in payload.tools if isinstance(tool.get("name"), str)
    }
    offered = [
        tool for tool in tools.definitions()
        if tool["name"] in requested
        and (role_allowed is None or tool["name"] in role_allowed)
        and (
            "manage" in caller_scopes
            or ("write" if tools.TOOLS[tool["name"]].side_effect == "write" else "read")
            in caller_scopes
        )
    ]
    if role_allowed is None:
        external = await mcp_execution.model_tools(
            session, user_id=claim.user_id, session_id=claim.session_id,
            caller_scopes=caller_scopes,
        )
        offered.extend(tool.definition() for tool in external)
    provider = get_settings().agent_model_provider

    async def generate():
        try:
            async for event in model.stream_provider(messages, offered, provider=provider):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except ModelUnavailable as exc:
            failure = {"type": "done", "stop_reason": "model_unavailable", "error": exc.reason}
            yield f"data: {json.dumps(failure, ensure_ascii=False)}\n\n"
        except ValueError as exc:
            failure = {"type": "done", "stop_reason": "invalid_request", "error": str(exc)}
            yield f"data: {json.dumps(failure, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "X-Agent-Run": claim.run_id,
        },
    )


@router.post("/internal/agent/tools/invoke")
async def invoke_tool(
    payload: ToolInvoke,
    session: Session,
    capability: CapabilityHeader = None,
):
    spec = tools.TOOLS.get(payload.name)
    writing = spec is not None and spec.side_effect == "write"
    claim, run, role_allowed = await _capability(session, capability, writing=writing)
    if payload.session_id and payload.session_id != claim.session_id:
        raise HTTPException(409, "Tool session does not match the active run")
    if role_allowed is not None and payload.name not in role_allowed:
        return {
            "ok": False,
            "code": "tool_not_allowed",
            "message": "Tool is not allowed for this role",
        }
    caller_scopes = await _caller_scopes(session, run)
    if spec is not None and not {"manage", "write" if writing else "read"}.intersection(
        caller_scopes
    ):
        return {"ok": False, "code": "scope_insufficient", "message": "Tool scope is required"}
    qualified = payload.name
    digest = None
    model_alias = payload.name.startswith(mcp_execution.MODEL_TOOL_PREFIX)
    if model_alias or mcp_execution.is_mcp_tool(payload.name):
        if model_alias:
            registered = await mcp_execution.model_tools(
                session, user_id=claim.user_id, session_id=claim.session_id,
                caller_scopes=caller_scopes,
            )
            tool = next((item for item in registered if item.name == payload.name), None)
            if tool is None:
                return {"ok": False, "code": "tool_not_allowed", "message": "MCP tool unavailable"}
            qualified, digest = tool.qualified_name, tool.config_digest
        decision = await mcp_execution.execute(
            session,
            user_id=claim.user_id,
            qualified_name=qualified,
            arguments=payload.args,
            config_digest_supplied=digest,
            caller_scopes=caller_scopes,
        )
        await session.commit()
        response = {"ok": decision.ok, "code": decision.code, "message": decision.message}
        if decision.result is not None:
            response["result"] = decision.result
        return response
    try:
        result = await tools.invoke(
            session,
            user_id=claim.user_id,
            name=payload.name,
            args=payload.args,
            run_id=claim.run_id,
            session_id=claim.session_id,
            invocation_id=payload.invocation_id,
            approval_id=payload.approval_id,
            approved=payload.approved,
            args_digest=payload.args_digest,
        )
    except tools.ToolRejected as exc:
        if exc.persist:
            await session.commit()
        else:
            await session.rollback()
        return {"ok": False, "code": exc.code, "message": exc.message}
    await session.commit()
    return {"ok": True, "result": result}
