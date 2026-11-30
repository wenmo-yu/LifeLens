"""Internal gateway used by the agent CLI.

Protected by a short-lived capability bound to user/session/run/attempt/
generation. These routes are deliberately excluded from the public OpenAPI
snapshot: the CLI is a local, trusted-by-capability caller, not a public API.
"""

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Annotated, Any

from anyio import CancelScope
from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import undefer

from app.core.config import get_settings
from app.core.database import get_session
from app.llm.provider import ModelUnavailable
from app.models.access_token import AccessToken
from app.models.agent import AgentSession
from app.models.run import AgentRun
from app.runtime import store as runtime_store
from app.runtime.agent import capability as caps
from app.runtime.agent import file_broker, mcp_execution, model, multi, tools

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
    continuation: dict | None = None


class ProgressCheckpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    next_turn: int = Field(ge=1, le=12)
    history: list[ModelMessage] = Field(max_length=40)
    usage: dict[str, int] = Field(max_length=2)
    citations: list[dict] = Field(max_length=50)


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
    now = runtime_store.now_seconds()
    if claim.expires_at <= now:
        raise HTTPException(401, "Capability expired")
    conditions = (
        AgentRun.id == claim.run_id,
        AgentRun.user_id == claim.user_id,
        AgentRun.session_id == claim.session_id,
        AgentRun.executor_kind == "agent",
        AgentRun.status == "running",
        AgentRun.attempts == claim.attempt,
        AgentRun.fencing_token == claim.fencing_token,
        AgentRun.lease_owner.is_not(None),
        AgentRun.lease_until > now,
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
    identity = (await session.execute(select(
        AgentSession.runtime_generation, AgentSession.workspace_id,
    ).where(
        AgentSession.id == claim.session_id,
        AgentSession.user_id == claim.user_id,
        AgentSession.status == "active",
    ))).one_or_none()
    if run is None or identity is None or identity.runtime_generation != claim.runtime_generation:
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
    if identity.workspace_id != "default":
        # Existing business evidence and profile tables are account-wide. Only
        # the default workspace has access to that shared collection.
        allowed = set(tools.TOOLS) if allowed is None else allowed
        allowed -= {"search_evidence", "get_profile"}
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


async def _wait_for_claim_end(factory: async_sessionmaker, token: str | None) -> None:
    """Watch the durable claim even while an upstream service is silent."""
    while True:
        await asyncio.sleep(0.5)
        async with factory() as watch:
            try:
                await _capability(watch, token)
            except HTTPException:
                return


async def _guarded_stream(
    source: AsyncGenerator[dict, None], factory: async_sessionmaker, token: str | None,
) -> AsyncGenerator[dict, None]:
    watcher = asyncio.create_task(_wait_for_claim_end(factory, token))
    frame = None
    try:
        while True:
            frame = asyncio.create_task(anext(source))
            done, _ = await asyncio.wait((frame, watcher), return_when=asyncio.FIRST_COMPLETED)
            if watcher in done:
                watcher.result()
                raise HTTPException(409, "Model stream lost its active claim")
            try:
                event = frame.result()
            except StopAsyncIteration:
                return
            yield event
    finally:
        tasks = [watcher] if frame is None else [watcher, frame]
        for task in tasks:
            task.cancel()
        with CancelScope(shield=True):
            await asyncio.gather(*tasks, return_exceptions=True)
            await source.aclose()


@router.post("/internal/agent/model/complete")
async def complete(
    payload: ModelRequest,
    session: Session,
    capability: CapabilityHeader = None,
):
    claim, run, role_allowed = await _capability(session, capability, writing=True)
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
            or ("write" if tool["side_effect"] != "read" else "read")
            in caller_scopes
        )
    ]
    if multi.MAIL_TOOLS.intersection(tool["name"] for tool in offered):
        member = await multi.member_for_run(session, run.id, run.session_id, run.user_id)
        if member is None:
            offered = [tool for tool in offered if tool["name"] not in multi.MAIL_TOOLS]
    offered = [
        tool for tool in offered
        if tool["name"] not in file_broker.FILE_TOOLS or await file_broker.can_use(
            session, claim.user_id, claim.session_id, run.actor_token_id,
            writing=tool["side_effect"] == "write",
        )
    ]
    if role_allowed is None:
        external = await mcp_execution.model_tools(
            session, user_id=claim.user_id, session_id=claim.session_id,
            caller_scopes=caller_scopes,
        )
        offered.extend(tool.definition() for tool in external)
    settings = get_settings()
    provider = settings.agent_model_provider
    if provider not in {"demo", "scripted"}:
        messages.insert(0, {
            "role": "system",
            "content": (
                "只引用本轮工具返回的 Evidence ID。请把支持结论的原文放在「」内，"
                "紧接 [Evidence: ID]。把个人推断、建议与引用原文分开。"
            ),
        })
    next_payload = dict(run.payload or {})
    if next_payload.get("model_inflight"):
        raise HTTPException(409, "The previous model turn has no committed checkpoint")
    limits = next_payload.get("agent_limits") or {}
    model_calls = int(next_payload.get("model_calls", 0))
    turn_limit = min(settings.agent_max_turns, int(limits.get("max_turns", 12)))
    input_limit = min(
        settings.agent_run_input_bytes, int(limits.get("max_input_bytes", 3_000_000))
    )
    input_bytes = len(json.dumps([messages, offered], ensure_ascii=False).encode("utf-8"))
    total_input = int(next_payload.get("reserved_input_bytes", 0)) + input_bytes
    reserved = int(next_payload.get("reserved_output_tokens", 0))
    total_output = settings.agent_model_max_tokens * settings.agent_max_turns
    output_limit = min(total_output, int(limits.get("max_output_tokens", total_output)))
    grant = min(settings.agent_model_max_tokens, output_limit - reserved)
    if total_input > input_limit or model_calls >= turn_limit:
        grant = 0
    if grant > 0:
        next_payload.update({
            "model_calls": model_calls + 1,
            "reserved_input_bytes": total_input,
            "reserved_output_tokens": reserved + grant,
            "model_inflight": True,
        })
    run.payload = next_payload
    await session.commit()

    async def generate():
        if grant <= 0:
            yield 'data: {"type":"done","stop_reason":"budget_exhausted"}\n\n'
            yield "data: [DONE]\n\n"
            return
        try:
            model_settings = settings.model_copy(update={"agent_model_max_tokens": grant})
            upstream = model.stream_provider(
                messages, offered, provider=provider, settings=model_settings,
            )
            factory = async_sessionmaker(session.bind)
            async with aclosing(_guarded_stream(upstream, factory, capability)) as stream:
                async for event in stream:
                    if event.get("type") == "done" and event.get("usage_known"):
                        actual = int((event.get("usage") or {}).get("output_tokens", 0))
                        if 0 <= actual < grant:
                            _, active, _ = await _capability(session, capability, writing=True)
                            accounting = dict(active.payload or {})
                            accounting["reserved_output_tokens"] -= grant - actual
                            active.payload = accounting
                            await session.commit()
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except HTTPException:
            await session.rollback()
            yield 'data: {"type":"done","stop_reason":"failed","error":"claim_lost"}\n\n'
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


@router.post("/internal/agent/checkpoint")
async def save_checkpoint(
    payload: ProgressCheckpoint, session: Session, capability: CapabilityHeader = None,
):
    _, run, _ = await _capability(session, capability, writing=True)
    checkpoint = payload.model_dump()
    if len(json.dumps(checkpoint, ensure_ascii=False).encode("utf-8")) > 90_000:
        raise HTTPException(422, "Checkpoint exceeds the context budget")
    stored = dict(run.payload or {})
    if payload.next_turn <= (stored.get("runner_checkpoint") or {}).get("next_turn", 0):
        raise HTTPException(409, "Checkpoint would move the run backwards")
    for key in (
        "pending_tool", "pending_turn", "pending_delegation",
        "approval_requested", "model_inflight",
    ):
        stored.pop(key, None)
    run.payload = {**stored, "runner_checkpoint": checkpoint}
    await session.commit()
    return {"ok": True}


@router.post("/internal/agent/tools/invoke")
async def invoke_tool(
    payload: ToolInvoke,
    session: Session,
    capability: CapabilityHeader = None,
):
    spec = tools.TOOLS.get(payload.name)
    writing = spec is not None and spec.side_effect != "read"
    claim, run, role_allowed = await _capability(session, capability, writing=True)
    if payload.session_id and payload.session_id != claim.session_id:
        raise HTTPException(409, "Tool session does not match the active run")
    if payload.continuation and (
        payload.name != "delegate_experts"
        or len(json.dumps(payload.continuation, ensure_ascii=False).encode("utf-8")) > 90_000
    ):
        raise HTTPException(422, "Invalid tool continuation")
    if role_allowed is not None and payload.name not in role_allowed:
        return {
            "ok": False,
            "code": "tool_not_allowed",
            "message": "Tool is not allowed for this role",
        }
    caller_scopes = await _caller_scopes(session, run)
    if payload.name in multi.MAIL_TOOLS and not await multi.member_for_run(
        session, run.id, run.session_id, run.user_id,
    ):
        return {"ok": False, "code": "team_required", "message": "Team membership is required"}
    if spec is not None and not {"manage", "write" if writing else "read"}.intersection(
        caller_scopes
    ):
        return {"ok": False, "code": "scope_insufficient", "message": "Tool scope is required"}
    state = dict(run.payload or {})
    calls = int(state.get("tool_calls_used", 0))
    if calls >= get_settings().agent_run_tool_calls:
        return {"ok": False, "code": "budget_exhausted", "message": "Tool budget exhausted"}
    run.payload = {**state, "tool_calls_used": calls + 1}
    # Only hold the scope lock through database-backed writes. External and
    # read-only requests can then be cancelled without waiting on network I/O.
    if not writing:
        await session.commit()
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
    async def reauthorize_write() -> None:
        _, active_run, allowed = await _capability(session, capability, writing=True)
        scopes = await _caller_scopes(session, active_run)
        if (
            active_run.actor_token_id != run.actor_token_id
            or (allowed is not None and payload.name not in allowed)
            or not {"write", "manage"}.intersection(scopes)
        ):
            raise HTTPException(403, "File write authority changed")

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
            actor_token_id=run.actor_token_id,
            fencing_token=claim.fencing_token,
            reauthorize=reauthorize_write if payload.name == "write_workspace_file" else None,
            continuation=payload.continuation,
        )
    except tools.ToolRejected as exc:
        if exc.persist:
            await session.commit()
        else:
            await session.rollback()
        return {"ok": False, "code": exc.code, "message": exc.message}
    await session.commit()
    return {"ok": True, "result": result}
