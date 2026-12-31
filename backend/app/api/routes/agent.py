"""Public agent API: sessions, turns, approvals and runtime diagnostics.

The API owns durable state. It never runs the loop; it records the turn and
returns 202, then the scheduler drives a CLI and commits the outcome.
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_session
from app.models.agent import AgentApproval, AgentArtifact, AgentRuntimeSlot, AgentToolLedger
from app.models.run import AgentRun
from app.runtime import heartbeat
from app.runtime.agent import career_tools, continuation, file_broker, store, tools
from app.runtime.agent import roles as role_service
from app.runtime.daemon import model_settings
from app.runtime.store import (
    DELETION,
    RunAccessRevoked,
    StaleInput,
    read_scope,
    require_run_actor,
    scope,
)
from app.schemas.agent import (
    ApprovalDecision,
    ApprovalPreview,
    ApprovalRead,
    ArtifactRead,
    FileEffectDecision,
    MessageRead,
    SessionCreate,
    SessionRead,
    TurnCreate,
)
from app.schemas.run import RunRead
from app.security import authorize_user
from app.security.auth import authorize_ops
from app.services.career_documents import render_document
from app.services.reports import preview_markdown

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]
User = Annotated[str, Query(min_length=1, max_length=128)]
Authorization = Annotated[str | None, Header()]
Idempotency = Annotated[str | None, Header(min_length=1, max_length=128)]


async def _authorize(session: AsyncSession, user_id: str, authorization: str | None, scope: str):
    return await authorize_user(
        session, user_id=user_id, authorization=authorization, required_scope=scope, touch=False
    )


async def _local_model_path(session: AsyncSession, authorization: str | None) -> Path:
    settings = get_settings()
    if not settings.desktop_model_settings_file or not settings.desktop_user_id:
        raise HTTPException(404, "Installed desktop model settings are unavailable")
    if settings.auth_mode != "required":
        raise HTTPException(403, "Desktop model settings require local authentication")
    await _authorize(session, settings.desktop_user_id, authorization, "manage")
    return Path(settings.desktop_model_settings_file)


@router.get("/desktop/model")
async def read_desktop_model(session: Session, authorization: Authorization = None):
    path = await _local_model_path(session, authorization)
    saved = await asyncio.to_thread(model_settings.load, path)
    settings = get_settings()
    return {
        **saved.model_dump(exclude={"api_key"}),
        "active_provider": settings.agent_model_provider,
        "active_model": settings.agent_model_name,
    }


@router.put("/desktop/model")
async def save_desktop_model(
    payload: model_settings.DesktopModelSettings, session: Session,
    authorization: Authorization = None,
):
    path = await _local_model_path(session, authorization)
    await asyncio.to_thread(model_settings.save, path, payload)
    return {"restart_required": True}


@router.post("/agent/sessions", response_model=SessionRead, status_code=201)
async def create_session(
    payload: SessionCreate, session: Session, authorization: Authorization = None
):
    await _authorize(session, payload.user_id, authorization, "write")
    try:
        record = await store.create_session(
            session,
            user_id=payload.user_id,
            title=payload.title,
            workspace_id=payload.workspace_id,
        )
    except RunAccessRevoked as exc:
        raise HTTPException(403, "Account access was revoked") from exc
    await session.commit()
    return record


@router.get("/agent/sessions", response_model=list[SessionRead])
async def list_sessions(
    session: Session, user_id: User, authorization: Authorization = None
):
    await _authorize(session, user_id, authorization, "read")
    epoch = await read_scope(session, user_id, DELETION)
    return [
        SessionRead.model_validate(row).model_copy(update={"history_epoch": epoch})
        for row in await store.list_sessions(session, user_id)
    ]


@router.get("/agent/sessions/{session_id}", response_model=SessionRead)
async def read_session(
    session_id: str, session: Session, user_id: User, authorization: Authorization = None
):
    await _authorize(session, user_id, authorization, "read")
    record = await store.get_session(session, user_id, session_id)
    if record is None:
        raise HTTPException(404, "Session not found")
    return record


@router.get("/agent/sessions/{session_id}/messages", response_model=list[MessageRead])
async def read_messages(
    session_id: str,
    session: Session,
    user_id: User,
    after_seq: Annotated[int, Query(ge=0)] = 0,
    before_seq: Annotated[int | None, Query(ge=1)] = None,
    latest: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    authorization: Authorization = None,
):
    await _authorize(session, user_id, authorization, "read")
    if await store.get_session(session, user_id, session_id) is None:
        raise HTTPException(404, "Session not found")
    if after_seq and (before_seq is not None or latest):
        raise HTTPException(422, "Choose a single history direction")
    return await store.read_messages(
        session, user_id=user_id, session_id=session_id, after_seq=after_seq,
        before_seq=before_seq, latest=latest or before_seq is not None, limit=limit,
    )


@router.post("/agent/sessions/{session_id}/runs", response_model=RunRead, status_code=202)
async def submit_turn(
    session_id: str,
    payload: TurnCreate,
    session: Session,
    authorization: Authorization = None,
    idempotency_key: Idempotency = None,
):
    principal = await _authorize(session, payload.user_id, authorization, "write")
    settings = get_settings()
    if payload.personal_selection is not None and (
        principal.token_id is None or not {"read", "manage"}.intersection(principal.scopes)
        or not (settings.personal_workspace_enabled or settings.desktop_user_id)
    ):
        raise HTTPException(403, "个人资料选材需要已认证的读写工作区")
    unavailable_sandbox = (
        settings.agent_sandbox == "appcontainer" and not settings.agent_sandbox_runtime
    )
    accept_new = False
    if settings.agent_runtime_enabled and not unavailable_sandbox:
        heartbeats = await heartbeat.read_status(
            session, stale_after_seconds=settings.agent_lease_seconds * 3,
        )
        accept_new = heartbeats["scheduler"]["healthy"]
    try:
        run, created = await store.submit_turn(
            session,
            user_id=payload.user_id,
            session_id=session_id,
            text=payload.text,
            personal_selection=(
                payload.personal_selection.model_dump(mode="json")
                if payload.personal_selection is not None else None
            ),
            personal_fingerprint=payload.personal_fingerprint,
            token_id=principal.token_id,
            request_key=idempotency_key or str(uuid4()),
            accept_new=accept_new,
        )
    except store.AgentRuntimeUnavailable as exc:
        if unavailable_sandbox:
            raise HTTPException(503, "The required Agent sandbox is unavailable.") from exc
        raise HTTPException(
            503, "Agent scheduler is unavailable. Start it and wait for its heartbeat.",
        ) from exc
    except store.AgentQueueFull as exc:
        raise HTTPException(429, str(exc)) from exc
    except store.AgentConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except RunAccessRevoked as exc:
        raise HTTPException(403, "Run permission was revoked") from exc
    data = RunRead.model_validate(run).model_dump(mode="json")
    await session.commit()
    return JSONResponse(status_code=202 if created else 200, content=data)


@router.get("/agent/approvals", response_model=list[ApprovalRead])
async def list_approvals(
    session: Session, user_id: User, authorization: Authorization = None
):
    await _authorize(session, user_id, authorization, "read")
    return await store.pending_approvals(session, user_id=user_id)


@router.get("/agent/approvals/{approval_id}/preview", response_model=ApprovalPreview)
async def preview_approval(
    approval_id: str, session: Session, user_id: User, authorization: Authorization = None,
):
    await _authorize(session, user_id, authorization, "write")
    entry = (await session.execute(
        select(AgentApproval, AgentRun.payload)
        .join(AgentRun, AgentRun.id == AgentApproval.run_id)
        .where(
            AgentApproval.id == approval_id, AgentApproval.user_id == user_id,
            AgentRun.user_id == user_id, AgentApproval.status == "pending",
            AgentRun.status == "waiting_confirmation",
        )
    )).one_or_none()
    if entry is None:
        raise HTTPException(404, "This approval is no longer pending")
    approval, state = entry
    current = continuation.read(state or {})
    pending = current.get("tool") or {}
    args = pending.get("args") or {}
    if (
        pending.get("approval_id") != approval.id
        or pending.get("tool") != approval.tool
        or pending.get("invocation_id") != approval.invocation_id
        or tools.digest_args(args) != approval.args_digest
    ):
        raise HTTPException(409, "The stored operation could not be verified")
    if approval.tool == "save_career_note":
        return ApprovalPreview(
            tool=approval.tool, target=str(args.get("title") or "职业笔记"),
            content=str(args.get("content") or ""),
        )
    if approval.tool == "write_workspace_file":
        return ApprovalPreview(
            tool=approval.tool, target=str(args.get("path") or ""),
            content=str(args.get("content") or ""),
            expected_version=args.get("expected_version"),
        )
    if approval.tool == "update_learning_progress":
        changes = [
            f"{label}：{args[key]}"
            for key, label in (("status", "状态"), ("actual_hours", "实际小时"),
                               ("note", "备注"), ("evidence_ids", "成果证据"))
            if key in args
        ]
        return ApprovalPreview(
            tool=approval.tool, target=str(args.get("skill") or "更新学习进度"),
            content="\n".join([
                f"计划 {args.get('plan_id')} · 阶段 {args.get('stage')}",
                f"当前期望版本 {args.get('expected_revision')}",
                *changes,
            ]),
        )
    if approval.tool == "activate_career_learning":
        revisions = args.get("revisions") or {}
        return ApprovalPreview(
            tool=approval.tool,
            target=str(args.get("title") or "激活职业学习步骤"),
            content="\n".join([
                f"学习记录 {args.get('learning_id')}",
                f"目标 {args.get('goal_id')}",
                f"周窗口 {args.get('week_start')}",
                f"预留 {args.get('planned_minutes')} 分钟",
                f"容量版本 {revisions.get('capacity_revision')} · "
                f"时间安排版本 {revisions.get('ledger_revision')}",
            ]),
        )
    if sources := career_tools.DRAFT_SOURCES.get(approval.tool):
        needs_fact_confirmation = False
        try:
            role = (state or {}).get("role") or {}
            draft = await career_tools.get_tool_result(
                session, user_id, approval.session_id, args.get("result_id"),
            )
            if draft.tool not in sources:
                raise ValueError("The stored result type does not match")
            if role and draft.tool not in role.get("tool_allowlist", []):
                raise ValueError("The role has no access to this draft")
            if role_id := role.get("role_id"):
                current_role = await role_service.get_role(
                    session, user_id=user_id, role_id=role_id,
                )
                if current_role is None or current_role.state != "active" or (
                    draft.tool not in current_role.tool_allowlist
                ):
                    raise ValueError("The role has no access to this draft")
            if approval.tool == "save_career_report":
                target = draft.data["title"]
                content = preview_markdown(target, draft.data["report"])
            elif approval.tool == "save_career_document":
                document = draft.data.get("_document")
                if not document:
                    raise ValueError("Generate a new document draft before approving")
                target = document["content"]["title"]
                content = render_document(document["content"], docx=False).decode()
            elif approval.tool == "save_job_analysis":
                values = draft.data.get("_analysis")
                if values is None:
                    raise ValueError("Generate a new draft before approving")
                target = values["title"]
                lines = [values["report"]["summary"], values["jd_text"],
                         values["report"]["recommendation"]]
                needs_fact_confirmation = career_tools.has_self_assessment(values["report"])
                if needs_fact_confirmation:
                    facts = values["report"]["self_assessment"]
                    lines.append(
                        "请确认这些是你本次实际提供的情况。\n"
                        f"已取得学历：{facts.get('education') or '未填写'}\n"
                        f"确认尚未掌握：{'、'.join(facts['confirmed_gaps']) or '未填写'}\n"
                        f"每周学习小时：{values['report']['weekly_hours']}"
                    )
                lines.extend(step["goal"] for step in values["learning_path"])
                content = "\n\n".join(lines)
            else:
                if "_message" not in draft.data:
                    raise ValueError("Generate a new proposal before approving")
                target = "保存待确认的画像建议"
                content = "\n".join(
                    f"{'移除' if item['action'] == 'remove' else '更新'} · {item['category']}"
                    f" / {item['name']} · 等级 {item.get('level', '—')}"
                    for item in draft.data["changes"]
                )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return ApprovalPreview(
            tool=approval.tool, target=target, content=content,
            requires_self_assessment_confirmation=needs_fact_confirmation,
        )
    raise HTTPException(409, "This operation does not support a verified preview")


@router.post("/agent/approvals/{run_id}/decision", response_model=RunRead)
async def decide_approval(
    run_id: str,
    payload: ApprovalDecision,
    session: Session,
    authorization: Authorization = None,
):
    await _authorize(session, payload.user_id, authorization, "write")
    try:
        run = await store.decide_approval(
            session, user_id=payload.user_id, run_id=run_id, approve=payload.approve,
            approval_id=payload.approval_id,
            confirm_self_assessment=payload.confirm_self_assessment,
        )
    except RunAccessRevoked as exc:
        raise HTTPException(403, "Run permission was revoked") from exc
    except StaleInput as exc:
        raise HTTPException(409, "Run inputs were deleted") from exc
    except store.AgentConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    if run is None:
        raise HTTPException(404, "Run not found")
    await session.commit()
    return run


@router.get("/agent/file-effects")
async def list_file_effects(session: Session, user_id: User, authorization: Authorization = None):
    await _authorize(session, user_id, authorization, "read")
    records = (await session.execute(select(AgentToolLedger.id, AgentToolLedger.run_id).where(
        AgentToolLedger.user_id == user_id, AgentToolLedger.tool == "write_workspace_file",
        AgentToolLedger.status == "unknown",
    ).order_by(AgentToolLedger.created_at.desc()).limit(50))).all()
    return [{"id": row.id, "run_id": row.run_id} for row in records]


@router.get("/agent/file-effects/{effect_id}")
async def inspect_file_effect(
    effect_id: str, session: Session, user_id: User, authorization: Authorization = None,
):
    principal = await _authorize(session, user_id, authorization, "read")
    return await _review_effect(session, user_id, effect_id, principal.token_id, None)


@router.post("/agent/file-effects/{effect_id}/decision")
async def decide_file_effect(
    effect_id: str, payload: FileEffectDecision, session: Session,
    authorization: Authorization = None,
):
    principal = await _authorize(session, payload.user_id, authorization, "write")
    await scope(session, payload.user_id)
    try:
        await require_run_actor(session, payload.user_id, principal.token_id)
    except RunAccessRevoked as exc:
        raise HTTPException(403, "File authority was revoked") from exc
    result = await _review_effect(
        session, payload.user_id, effect_id, principal.token_id, payload.confirm,
    )
    await session.commit()
    return result


async def _review_effect(session, user_id, effect_id, token_id, confirm):
    try:
        return await file_broker.review_effect(
            session, user_id=user_id, effect_id=effect_id, token_id=token_id, confirm=confirm,
        )
    except file_broker.BrokerRejected as exc:
        status = {"file_not_found": 404, "workspace_not_authorized": 403}.get(exc.code, 409)
        raise HTTPException(status, exc.message) from exc
    except OSError as exc:
        raise HTTPException(409, "Workspace file could not be verified") from exc


@router.get("/agent/artifacts", response_model=list[ArtifactRead])
async def list_artifacts(
    session: Session,
    user_id: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    authorization: Authorization = None,
):
    await _authorize(session, user_id, authorization, "read")
    return list(
        await session.scalars(
            select(AgentArtifact)
            .where(AgentArtifact.user_id == user_id)
            .order_by(AgentArtifact.created_at.desc(), AgentArtifact.id.desc())
            .limit(limit)
        )
    )


@router.get("/agent/artifacts/{artifact_id}", response_model=ArtifactRead)
async def read_artifact(
    artifact_id: str,
    session: Session,
    user_id: User,
    authorization: Authorization = None,
):
    await _authorize(session, user_id, authorization, "read")
    artifact = await session.scalar(
        select(AgentArtifact).where(
            AgentArtifact.id == artifact_id, AgentArtifact.user_id == user_id
        )
    )
    if artifact is None:
        raise HTTPException(404, "Artifact not found")
    return artifact


@router.get("/runtime/capabilities")
async def runtime_capabilities(
    session: Session, user_id: User, authorization: Authorization = None
):
    await _authorize(session, user_id, authorization, "read")
    settings = get_settings()
    return {
        "protocol": 1,
        "agent_runtime_enabled": settings.agent_runtime_enabled,
        "executor_kinds": ["workflow", "agent"],
        "model_provider": settings.agent_model_provider,
        "sandbox_mode": settings.agent_sandbox,
        "session_runtime_reuse": settings.agent_reuse_session_runtime,
        "limits": {
            "max_running": settings.agent_max_running,
            "warm_target": settings.agent_warm_target,
            "warm_max": settings.agent_warm_max,
            "total_process_cap": settings.agent_total_cap,
            "lease_seconds": settings.agent_lease_seconds,
            "turn_timeout_seconds": settings.agent_turn_timeout_seconds,
        },
        "read_only_tools": tools.read_tools(),
        "write_tools": tools.write_tools(),
        "tool_ledger": True,
        "roles": {
            "enabled": True,
            "templates": sorted(role_service.ROLE_TEMPLATES),
            "tool_narrowing": True,
        },
    }


@router.get("/runtime/status")
async def runtime_status(
    session: Session, user_id: User, authorization: Authorization = None,
    instance: bool = False,
):
    """Pool and admission diagnostics from durable state (no daemon IPC needed)."""

    if instance:
        await authorize_ops(session, authorization=authorization)
    else:
        await _authorize(session, user_id, authorization, "read")
    settings = get_settings()
    slots = []
    if instance or (settings.auth_mode == "disabled" and settings.app_env != "production"):
        slots = list(await session.execute(
            select(AgentRuntimeSlot.state, func.count()).group_by(AgentRuntimeSlot.state)
        ))
    run_scope = [AgentRun.executor_kind == "agent"]
    approval_scope = [AgentApproval.status == "pending"]
    if not instance:
        run_scope.append(AgentRun.user_id == user_id)
        approval_scope.append(AgentApproval.user_id == user_id)
    runs = list(await session.execute(
        select(AgentRun.status, func.count()).where(*run_scope).group_by(AgentRun.status)
    ))
    approvals = await session.scalar(
        select(func.count()).select_from(AgentApproval)
        .join(AgentRun, AgentRun.id == AgentApproval.run_id)
        .where(*approval_scope, *run_scope, AgentRun.status == "waiting_confirmation")
    )
    expired = await session.scalar(
        select(func.count())
        .select_from(AgentRun)
        .where(
            *run_scope,
            AgentRun.status == "running",
            AgentRun.lease_until.is_not(None),
            AgentRun.lease_until <= int(datetime.now(UTC).timestamp()),
        )
    )
    heartbeats = await heartbeat.read_status(
        session, stale_after_seconds=settings.agent_lease_seconds * 3
    )
    if instance:
        heartbeats["scheduler"]["saturated"] = (
            dict(runs).get("running", 0) >= settings.agent_max_running
        )
    return {
        "protocol": 1,
        "slots": {state: count for state, count in slots},
        "runs": {state: count for state, count in runs},
        "pending_approvals": approvals or 0,
        "expired_leases": expired or 0,
        "heartbeats": heartbeats,
        "generated_at": datetime.now(UTC).isoformat(),
    }
