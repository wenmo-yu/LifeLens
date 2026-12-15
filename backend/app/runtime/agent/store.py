"""Durable agent-plane storage.

The rules this module enforces:

* a run is claimed with a fencing token; every later write must present it;
* ``acknowledged``, ``settled`` and ``committed`` are separate events and
  separate stages, so a crashed CLI cannot look successful;
* event ``seq`` is allocated inside the same transaction as the event row;
* a bound runtime generation is immutable for that run; a stale generation is
  rejected instead of overwriting newer facts;
* session history is append-only and ordered by ``message_seq``.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, undefer

from app.core.config import get_settings
from app.models.agent import AgentApproval, AgentMessage, AgentSession
from app.models.evidence import Evidence
from app.models.multi import AgentTask
from app.models.run import TERMINAL, AgentRun, RunEvent
from app.runtime.agent import context, continuation, execution, personal_tools
from app.runtime.agent.capability import Capability
from app.runtime.store import (
    ACTIVE_QUEUE,
    DELETION,
    RunAccessRevoked,
    StaleInput,
    close_agent_barriers,
    end,
    now_seconds,
    read_scope,
    require_run_actor,
)
from app.runtime.store import (
    scope as lock_user_scope,
)
from app.security.auth import account_was_deleted
from app.services.citations import supported_references

# Must stay in sync with contracts/agent-runtime-v1.json (asserted in tests).
RUN_EVENT_KINDS = (
    "run.queued",
    "run.started",
    "run.acknowledged",
    "team.waiting",
    "message.delta",
    "message.completed",
    "tool.requested",
    "tool.completed",
    "approval.requested",
    "approval.resolved",
    "run.settled",
    "run.committed",
    "run.interrupted",
    "run.failed",
    "run.cancelled",
    "privacy.redacted",
)


class AgentConflict(ValueError):
    """The request contradicts durable state (wrong session, duplicate, closed)."""


class AgentRuntimeUnavailable(RuntimeError):
    """The API cannot accept a new turn while the scheduler is unavailable."""


class AgentQueueFull(AgentConflict):
    """The user's outstanding Agent runs have reached the admission limit."""


class StaleClaim(Exception):
    """The claim's fencing token or runtime generation is no longer current."""


@dataclass(frozen=True)
class AgentClaim:
    run_id: str
    user_id: str
    session_id: str
    owner: str
    attempt: int
    fencing_token: int
    text: str
    # Durable recovery state (pending approval/tool) survives CLI and daemon
    # restarts; a claim without one simply carries an empty dict.
    payload: dict = field(default_factory=dict)


@dataclass(frozen=True)
class AgentEvent:
    seq: int
    kind: str
    data: dict


async def create_session(
    session: AsyncSession, *, user_id: str, title: str = "", workspace_id: str = "default"
) -> AgentSession:
    await lock_user_scope(session, user_id)
    if await account_was_deleted(session, user_id):
        raise RunAccessRevoked
    record = AgentSession(user_id=user_id, title=title[:200], workspace_id=workspace_id[:36])
    session.add(record)
    await session.flush()
    return record


async def get_session(
    session: AsyncSession, user_id: str, session_id: str, *, lock: bool = False
) -> AgentSession | None:
    query = select(AgentSession).where(
        AgentSession.id == session_id, AgentSession.user_id == user_id
    )
    if lock:
        query = query.with_for_update()
    return await session.scalar(query)


async def list_sessions(
    session: AsyncSession, user_id: str, *, limit: int = 50
) -> list[AgentSession]:
    return list(
        await session.scalars(
            select(AgentSession)
            .where(AgentSession.user_id == user_id)
            .order_by(AgentSession.updated_at.desc())
            .limit(limit)
        )
    )


async def _next_message_seq(session: AsyncSession, record: AgentSession) -> int:
    result = await session.execute(
        update(AgentSession)
        .where(AgentSession.id == record.id)
        .values(head_revision=AgentSession.head_revision + 1, updated_at=func.now())
    )
    if result.rowcount != 1:
        raise AgentConflict("Session disappeared while appending a message")
    await session.refresh(record, ["head_revision"])
    return record.head_revision


async def append_message(
    session: AsyncSession,
    *,
    record: AgentSession,
    role: str,
    content: str,
    run_id: str | None = None,
    citations: list | None = None,
) -> AgentMessage:
    seq = await _next_message_seq(session, record)
    message = AgentMessage(
        session_id=record.id,
        user_id=record.user_id,
        run_id=run_id,
        role=role,
        content=content,
        citations=citations or [],
        message_seq=seq,
    )
    session.add(message)
    await session.flush()
    return message


async def read_messages(
    session: AsyncSession,
    *,
    user_id: str,
    session_id: str,
    after_seq: int = 0,
    limit: int = 100,
    latest: bool = False,
    through_seq: int | None = None,
    before_seq: int | None = None,
    model_run_id: str | None = None,
    model_personal_snapshot: str | None = None,
) -> list[AgentMessage]:
    query = select(AgentMessage).where(
        AgentMessage.session_id == session_id,
        AgentMessage.user_id == user_id,
        AgentMessage.message_seq > after_seq,
    )
    if through_seq is not None:
        query = query.where(AgentMessage.message_seq <= through_seq)
    if before_seq is not None:
        query = query.where(AgentMessage.message_seq < before_seq)
    if model_run_id is not None:
        origin = select(AgentRun.id).where(
            AgentRun.id == AgentMessage.run_id, AgentRun.user_id == user_id,
        )
        snapshot = AgentRun.payload["personal_snapshot"].as_string()
        if model_personal_snapshot is not None:
            query = query.where(origin.where(snapshot == model_personal_snapshot).exists())
        else:
            query = query.where(~origin.where(snapshot.is_not(None)).exists())
    sort_key = AgentMessage.message_seq.desc() if latest else AgentMessage.message_seq
    rows = list(await session.scalars(query.order_by(sort_key).limit(limit)))
    if latest:
        rows.reverse()
    return rows


async def submit_turn(
    session: AsyncSession,
    *,
    user_id: str,
    session_id: str,
    text: str,
    token_id: str | None,
    request_key: str,
    accept_new: bool = True,
    personal_selection: dict | None = None,
    personal_fingerprint: str | None = None,
) -> tuple[AgentRun, bool]:
    """Queue input durably. Claiming the run appends it to the session history."""

    await lock_user_scope(session, user_id)
    record = await get_session(session, user_id, session_id, lock=True)
    if record is None:
        raise AgentConflict("Session not found")
    if record.status != "active":
        raise AgentConflict("Session is closed")
    await require_run_actor(session, user_id, token_id)

    import hashlib
    import json

    identity = ["agent_turn", session_id, text, personal_selection or {}]
    if personal_fingerprint:
        identity.append(personal_fingerprint)
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    existing = await session.scalar(
        select(AgentRun).where(AgentRun.user_id == user_id, AgentRun.request_key == request_key)
    )
    if existing is not None:
        if existing.request_hash != digest:
            raise AgentConflict("Idempotency-Key was already used with different input")
        return existing, False
    if not accept_new:
        raise AgentRuntimeUnavailable("Agent scheduler is unavailable")
    if not await available_agent_slots(session, user_id):
        raise AgentQueueFull("Too many active agent runs for this user")

    from app.models.role import AgentRole
    from app.runtime.agent.roles import role_snapshot

    payload = {
        "session_id": session_id, "text": text, "user_input_pending": True, "retry_failures": 0,
    }
    if personal_selection:
        # B301/Z01：选材存在时必须先预览并携带匹配的指纹。服务端不再静默
        # 为省略指纹的调用方生成指纹，否则绕过「先预览、后发送」契约。
        if not personal_fingerprint:
            raise AgentConflict("请先预览所选资料后再发送")
        if record.workspace_id != "default":
            raise AgentConflict("Personal sources require the personal workspace")
        from app.services.intelligence import migration as migration_service

        try:
            await migration_service.require_owner_ready(session, user_id)
        except migration_service.OwnerMigrationRequired as exc:
            raise AgentConflict(str(exc)) from exc
        try:
            fingerprint = await personal_tools.selection_fingerprint(
                session, user_id, personal_selection,
            )
            if fingerprint != personal_fingerprint:
                raise AgentConflict("选材已变化，请重新预览后发送")
            payload["personal_snapshot"] = fingerprint
            payload["personal_history_confined"] = True
        except (LookupError, ValueError) as exc:
            raise AgentConflict(str(exc)) from exc
        payload["personal_selection"] = personal_selection
    elif personal_fingerprint:
        # B301/Z01：无选材时拒绝孤立指纹，避免伪造或残留的预览凭据被接受。
        raise AgentConflict("没有选材时不能提交预览指纹")
    role = await session.scalar(select(AgentRole).where(
        AgentRole.user_id == user_id, AgentRole.session_id == session_id,
        AgentRole.workspace_id == record.workspace_id,
    ))
    if role is not None:
        if personal_selection:
            raise AgentConflict("Roles cannot inherit personal source authorization")
        if role.state != "active":
            raise AgentConflict("Role is not active")
        try:
            # Old role records accepted budgets above the runtime maximum.
            requested = dict(role.budget)
            if type(requested.get("max_turns")) is int:
                requested["max_turns"] = min(
                    requested["max_turns"], execution.MAX_AGENT_TURNS,
                )
            payload["agent_limits"] = execution.effective_limits(
                execution.limits(requested), get_settings(),
            )
        except execution.InvalidExecutionSpec as exc:
            raise AgentConflict(str(exc)) from exc
        payload["role"] = role_snapshot(role)
    run = AgentRun(
        user_id=user_id,
        actor_token_id=token_id,
        request_key=request_key,
        request_hash=digest,
        payload=payload,
        operation="agent_turn",
        executor_kind="agent",
        session_id=session_id,
        status="queued",
        confirmation="none",
        created_at=datetime.now(UTC),
        input_epoch=await read_scope(session, user_id, DELETION),
    )
    session.add(run)
    await session.flush()
    await _append(session, run, None, "run.queued", {"session_id": session_id, "attempt": 0})
    return run, True


async def available_agent_slots(session: AsyncSession, user_id: str) -> int:
    """Caller holds the user admission lock when reserving a batch."""
    pending = await session.scalar(
        select(func.count())
        .select_from(AgentRun)
        .where(
            AgentRun.user_id == user_id,
            AgentRun.executor_kind == "agent",
            AgentRun.status.not_in(TERMINAL),
        )
    )
    return max(0, get_settings().agent_pending_per_user - (pending or 0))


async def _append(
    session: AsyncSession,
    run: AgentRun,
    claim: AgentClaim | None,
    kind: str,
    data: dict[str, Any],
    *,
    generation: int | None = None,
) -> int:
    """Allocate seq and write the event; rejects stale claims atomically."""

    conditions = [AgentRun.id == run.id, AgentRun.status.not_in(TERMINAL)]
    if claim is not None:
        conditions.append(AgentRun.fencing_token == claim.fencing_token)
    result = await session.execute(
        update(AgentRun).where(*conditions).values(event_seq=AgentRun.event_seq + 1)
    )
    if result.rowcount != 1:
        raise StaleClaim("Run moved to another attempt or reached a terminal state")
    await session.refresh(run, ["event_seq", "status", "fencing_token"])
    body = dict(data)
    body.setdefault("attempt", claim.attempt if claim else 0)
    if generation is not None:
        body["runtime_generation"] = generation
    event = RunEvent(
        run_id=run.id,
        seq=run.event_seq,
        user_id=run.user_id,
        generation=generation or (claim.attempt if claim else 0),
        event_type=kind,
        data=body,
    )
    session.add(event)
    await session.flush()
    return run.event_seq


async def claim_agent_run(
    session: AsyncSession, *, owner: str, max_running: int
) -> AgentClaim | None:
    """CAS-claim one queued agent run, respecting admission and session exclusivity."""

    # Reserve the instance admission row before counting runs. An empty user
    # id is reserved for this internal lock and cannot be issued an API token.
    await lock_user_scope(session, "", "agent_admission")
    now = now_seconds()
    abandoned = list(await session.scalars(
        select(AgentRun).where(
            AgentRun.executor_kind == "agent",
            AgentRun.status.in_((*ACTIVE_QUEUE, "waiting_confirmation")),
            AgentRun.created_at <= datetime.now(UTC) - timedelta(
                hours=get_settings().run_pending_hours,
            ),
        ).order_by(AgentRun.created_at).limit(16).with_for_update(skip_locked=True)
    ))
    for run in abandoned:
        await end(session, run, "failed", reason="run_expired")
    expired = list(
        await session.scalars(
            select(AgentRun)
            .options(undefer(AgentRun.payload))
            .where(
                AgentRun.executor_kind == "agent",
                AgentRun.status == "running",
                (AgentRun.lease_until.is_(None)) | (AgentRun.lease_until <= now),
            )
            .order_by(AgentRun.lease_until)
            .limit(max_running)
            .with_for_update(skip_locked=True)
        )
    )
    for run in expired:
        run.fencing_token += 1
        uncertain = (run.payload or {}).get("model_inflight")
        if uncertain or not _record_retry(run):
            reason = "model_interrupted" if uncertain else "lease_expired"
            await end(session, run, "failed", reason=reason)
            continue
        run.status = "interrupted"
        run.lease_owner = None
        run.lease_until = None
        run.error_code = "lease_expired"
        await _append(session, run, None, "run.interrupted", {"reason": "lease_expired"})
    if expired:
        await session.flush()

    owning_states = ("running", "waiting_confirmation")
    active = (await session.execute(
        select(AgentRun.session_id, AgentRun.status).where(
            AgentRun.executor_kind == "agent", AgentRun.status.in_(owning_states)
        )
    )).all()
    if sum(status == "running" for _, status in active) >= max_running:
        return None
    busy_sessions = {session_id for session_id, _ in active if session_id}

    older = aliased(AgentRun)
    has_predecessor = select(older.id).where(
        older.session_id == AgentRun.session_id,
        older.executor_kind == "agent",
        older.status.in_(ACTIVE_QUEUE),
        or_(
            older.created_at < AgentRun.created_at,
            and_(older.created_at == AgentRun.created_at, older.id < AgentRun.id),
        ),
    ).exists()
    waiting_for_team = select(AgentTask.id).where(
        AgentTask.run_id == AgentRun.id,
        AgentTask.parent_id.is_(None),
        AgentTask.status == "waiting",
    ).exists()
    query = (
        select(AgentRun)
        .options(undefer(AgentRun.payload))
        .where(
            AgentRun.executor_kind == "agent",
            AgentRun.status.in_(ACTIVE_QUEUE),
            ~has_predecessor,
            ~waiting_for_team,
        )
    )
    if busy_sessions:
        query = query.where(AgentRun.session_id.not_in(busy_sessions))
    run = await session.scalar(
        query.order_by(AgentRun.created_at, AgentRun.id).limit(1).with_for_update(skip_locked=True)
    )
    if run is None:
        return None
    if not run.session_id:
        raise AgentConflict("Agent run has no session")
    # Updating the session serializes claims from separate schedulers on both
    # PostgreSQL and SQLite; recheck ownership after obtaining the write lock.
    locked = await session.execute(
        update(AgentSession)
        .where(AgentSession.id == run.session_id, AgentSession.status == "active")
        .values(updated_at=AgentSession.updated_at)
    )
    if locked.rowcount != 1:
        raise AgentConflict("Session is not active")
    owner_exists = await session.scalar(
        select(AgentRun.id).where(
            AgentRun.session_id == run.session_id,
            AgentRun.executor_kind == "agent",
            AgentRun.status.in_(owning_states),
        ).limit(1)
    )
    if owner_exists:
        return None
    # Another SQLite scheduler may have changed the selected row while this
    # transaction was acquiring the session write lock.
    await session.refresh(run, ["status", "attempts", "payload", "fencing_token"])
    if run.status not in ACTIVE_QUEUE:
        return None
    payload = dict(run.payload or {})
    if payload.get("personal_selection"):
        # F9: a run queued before the owner migration state was fenced must not
        # use the new personal authority until the owner is ready.
        from app.services.intelligence import migration as migration_service

        state = await migration_service.owner_migration_status(
            session, run.user_id, persist=False,
        )
        if not state["ready"]:
            await end(session, run, "failed", reason="owner_migration_required")
            await session.flush()
            return None
        # F7: a legacy personal-selection run without the frozen snapshot and
        # confinement contract cannot prove what was authorised. Never replay
        # it; retire it and require a new turn/authorisation.
        if (
            not isinstance(payload.get("personal_snapshot"), str)
            or not payload.get("personal_snapshot")
            or payload.get("personal_history_confined") is not True
        ):
            await end(session, run, "failed", reason="legacy_contract_required")
            await session.flush()
            return None
    if payload.pop("user_input_pending", False):
        record = await get_session(session, run.user_id, run.session_id)
        message = await append_message(
            session, record=record, role="user", content=str(payload.get("text", "")),
            run_id=run.id,
        )
        payload["input_message_seq"] = message.message_seq
    run.status = "running"
    run.fencing_token += 1
    run.attempts += 1
    run.lease_owner = owner
    run.lease_until = now + get_settings().agent_lease_seconds
    run.payload = payload
    await _append(
        session,
        run,
        None,
        "run.started",
        {"attempt": run.attempts, "session_id": run.session_id},
    )
    return AgentClaim(
        run_id=run.id,
        user_id=run.user_id,
        session_id=run.session_id,
        owner=owner,
        attempt=run.attempts,
        fencing_token=run.fencing_token,
        text=str(payload.get("text", "")),
        payload=dict(payload),
    )


async def bind_generation(
    session: AsyncSession, *, claim: AgentClaim
) -> int:
    """Atomically bump and return the session runtime generation for this bind."""

    await lock_user_scope(session, claim.user_id)
    run = await _lock_claim(session, claim)
    if (
        run.status != "running" or run.lease_owner != claim.owner
        or (run.lease_until or 0) <= now_seconds()
    ):
        raise StaleClaim("Claim is no longer current")
    await require_run_authority(session, run)
    record = await get_session(session, claim.user_id, claim.session_id, lock=True)
    if record is None or record.status != "active":
        raise AgentConflict("Session is not bindable")
    record.runtime_generation += 1
    await session.flush()
    return record.runtime_generation


async def _lock_claim(session: AsyncSession, claim: AgentClaim) -> AgentRun:
    run = await session.scalar(
        select(AgentRun)
        .options(undefer(AgentRun.payload))
        .where(
            AgentRun.id == claim.run_id,
            AgentRun.user_id == claim.user_id,
            AgentRun.session_id == claim.session_id,
            AgentRun.executor_kind == "agent",
            AgentRun.attempts == claim.attempt,
            AgentRun.fencing_token == claim.fencing_token,
            AgentRun.status.in_(("running", "waiting_confirmation")),
        )
        .with_for_update()
    )
    if run is None:
        raise StaleClaim("Claim is no longer current")
    return run


async def require_run_authority(session: AsyncSession, run: AgentRun) -> None:
    await require_run_actor(session, run.user_id, run.actor_token_id)
    if run.input_epoch != await read_scope(session, run.user_id, DELETION):
        raise StaleInput("Agent inputs were deleted")


async def require_active_execution(
    session: AsyncSession, claim: AgentClaim | Capability, *, generation: int,
    lock: bool,
) -> tuple[AgentRun, AgentSession]:
    """Validate one execution identity under the same lock order as revocation."""
    if lock:
        await lock_user_scope(session, claim.user_id)
    predicates = [
        AgentRun.id == claim.run_id, AgentRun.user_id == claim.user_id,
        AgentRun.session_id == claim.session_id, AgentRun.executor_kind == "agent",
        AgentRun.status == "running", AgentRun.attempts == claim.attempt,
        AgentRun.fencing_token == claim.fencing_token, AgentRun.lease_owner.is_not(None),
        AgentRun.lease_until > now_seconds(),
    ]
    if isinstance(claim, AgentClaim):
        predicates.append(AgentRun.lease_owner == claim.owner)
    if lock:
        held = await session.execute(update(AgentRun).where(*predicates).values(
            fencing_token=AgentRun.fencing_token,
        ))
        if held.rowcount != 1:
            raise StaleClaim("Claim is no longer current")
    run = await session.scalar(
        select(AgentRun).options(undefer(AgentRun.payload)).where(*predicates)
        .execution_options(populate_existing=True)
    )
    record = await get_session(session, claim.user_id, claim.session_id)
    if run is None or record is None or record.status != "active" or (
        generation != record.runtime_generation
    ):
        raise StaleClaim("Claim is no longer current")
    await require_run_authority(session, run)
    return run, record


async def acknowledge(
    session: AsyncSession, *, claim: AgentClaim, generation: int, slot_id: str
) -> int:
    """Record ACK: the CLI accepted the run. This is not success."""

    run, _ = await require_active_execution(session, claim, generation=generation, lock=True)
    run.result = {
        "acknowledged": {
            "attempt": claim.attempt,
            "runtime_generation": generation,
            "slot_id": slot_id,
        }
    }
    return await _append(
        session,
        run,
        claim,
        "run.acknowledged",
        {"attempt": claim.attempt, "slot_id": slot_id},
        generation=generation,
    )


async def append_event(
    session: AsyncSession,
    *,
    claim: AgentClaim,
    generation: int,
    kind: str,
    data: dict[str, Any],
) -> int:
    run, _ = await require_active_execution(session, claim, generation=generation, lock=True)
    if generation != (run.result or {}).get("acknowledged", {}).get("runtime_generation"):
        raise StaleClaim("runtime_generation does not match the acknowledged bind")
    private_turn = (run.payload or {}).get("personal_selection")
    if private_turn and kind in {"message.delta", "message.completed"}:
        # The user can replay persisted SSE events even after a failed run. Publish
        # selected-source answers only through the authorization-checked commit.
        return run.event_seq
    return await _append(session, run, claim, kind, data, generation=generation)


async def settle(
    session: AsyncSession,
    *,
    claim: AgentClaim,
    generation: int,
    stop_reason: str,
    text: str,
    citations: list | None = None,
    usage: dict | None = None,
    error: str = "",
) -> AgentRun:
    """Persist settled + committed and only then move the run to terminal."""

    run, record = await require_active_execution(session, claim, generation=generation, lock=True)
    acknowledged = (run.result or {}).get("acknowledged", {})
    if generation != acknowledged.get("runtime_generation"):
        raise StaleClaim("Cannot settle a run from a stale runtime generation")
    model_state = run.payload or {}
    usage = model_state.get("model_usage") or usage
    if model_state.get("personal_selection"):
        current = await personal_tools.current_selection(session, run)
        if not current:
            stop_reason, error, text, citations = "failed", "personal_selection_changed", "", []
        if not usage and model_state.get("model_calls"):
            usage = {"usage_known": False}
    role = (run.payload or {}).get("role") or {}
    schema = role.get("output_schema") or {}
    if stop_reason == "completed" and not execution.valid_output(schema, text):
        stop_reason, error, text, citations = "failed", "invalid_role_output", "", []
    if stop_reason == "completed":
        cited_ids = {
            str(item["evidence_id"]) for item in citations or [] if item.get("evidence_id")
        }
        visible = (await session.execute(select(Evidence.id, Evidence.content).where(
            Evidence.user_id == claim.user_id, Evidence.id.in_(cited_ids),
        ))).all() if cited_ids else []
        try:
            citations = supported_references(text, dict(visible))
        except ValueError:
            stop_reason, error, text, citations = "failed", "invalid_evidence_citation", "", []
    await _append(
        session,
        run,
        claim,
        "run.settled",
        {"stop_reason": stop_reason, "usage": usage or {}, **({"error": error} if error else {})},
        generation=generation,
    )
    if text and stop_reason == "completed":
        await append_message(
            session,
            record=record,
            role="assistant",
            content=text,
            run_id=run.id,
            citations=citations or [],
        )
        if not (run.payload or {}).get("personal_snapshot"):
            record.context_memory = context.update_memory(
                record.context_memory, claim.text, text, epoch=run.input_epoch,
                message_seq=(run.payload or {}).get("input_message_seq"),
            )
    await _append(
        session,
        run,
        claim,
        "run.committed",
        {"stop_reason": stop_reason, "message_chars": len(text)},
        generation=generation,
    )
    run.status = "succeeded" if stop_reason == "completed" else "failed"
    run.error_code = None if stop_reason == "completed" else (error or stop_reason)[:40]
    run.result = {
        "acknowledged": acknowledged,
        "message": text,
        "citations": citations or [],
        "usage": usage or {},
        "estimated_input_tokens": (run.payload or {}).get("estimated_input_tokens", 0),
        "stop_reason": stop_reason,
    }
    if saved_outputs := model_state.get("saved_outputs"):
        run.result = {**run.result, "saved_outputs": saved_outputs}
    run.lease_owner = None
    run.lease_until = None
    run.payload = {
        key: model_state[key] for key in (
            "personal_snapshot", "personal_selection", "personal_history_confined",
        ) if key in model_state
    }
    await close_agent_barriers(session, run.id)
    await session.flush()
    return run


async def wait_for_approval(
    session: AsyncSession,
    *,
    claim: AgentClaim,
    generation: int,
    invocation_id: str,
    tool: str,
    args_digest: str,
    scope: str = "",
    pending_turn: dict | None = None,
    pending_tool: dict | None = None,
) -> AgentApproval:
    await lock_user_scope(session, claim.user_id)
    run = await _lock_claim(session, claim)
    if generation != (run.result or {}).get("acknowledged", {}).get("runtime_generation"):
        raise StaleClaim("Cannot request approval from a stale runtime generation")
    approval = await session.scalar(
        select(AgentApproval).where(
            AgentApproval.run_id == run.id, AgentApproval.invocation_id == invocation_id
        )
    )
    if approval is not None and (
        approval.args_digest != args_digest
        or approval.tool != tool
        or approval.session_id != claim.session_id
    ):
        raise AgentConflict(
            "Approval already exists for this invocation with different parameters"
        )
    previous = dict(run.payload or {})
    current = continuation.read(previous)
    if run.status == "waiting_confirmation":
        if approval is not None and current.get("kind") == "waiting_approval" and (
            (current.get("tool") or {}).get("approval_id") == approval.id
        ):
            return approval
        raise StaleClaim("Run is already waiting for approval")
    await require_active_execution(session, claim, generation=generation, lock=True)
    if approval is not None:
        raise AgentConflict("An approval has already been recorded for this invocation")
    approval = AgentApproval(
        run_id=run.id,
        user_id=run.user_id,
        session_id=run.session_id,
        invocation_id=invocation_id,
        tool=tool,
        args_digest=args_digest,
        scope=scope[:100],
    )
    session.add(approval)
    await session.flush()

    # Persist the barrier itself, not just a flag: a restarted CLI or daemon
    # must be able to replay exactly one invocation after approval.
    run.payload = continuation.replace(previous, {
        "kind": "waiting_approval",
        "tool": {**(pending_tool or {}), "approval_id": approval.id},
        "round": pending_turn,
    })
    run.confirmation = "pending"
    run.status = "waiting_confirmation"
    run.lease_owner = None
    run.lease_until = None
    await _append(
        session,
        run,
        claim,
        "approval.requested",
        {
            "approval_id": approval.id,
            "invocation_id": invocation_id,
            "args_digest": args_digest,
            "tool": tool,
            "scope": scope,
        },
        generation=generation,
    )
    await session.flush()
    return approval


async def decide_approval(
    session: AsyncSession, *, user_id: str, run_id: str, approve: bool,
    approval_id: str, confirm_self_assessment: bool = False,
) -> AgentRun | None:
    await lock_user_scope(session, user_id)
    run = await session.scalar(
        select(AgentRun).options(undefer(AgentRun.payload))
        .where(AgentRun.id == run_id, AgentRun.user_id == user_id).with_for_update()
    )
    if run is None:
        return None
    if run.executor_kind != "agent":
        raise AgentConflict("This run does not use Agent approvals")
    approval = await session.scalar(
        select(AgentApproval).where(
            AgentApproval.id == approval_id, AgentApproval.run_id == run_id,
            AgentApproval.user_id == user_id,
        )
    )
    state = continuation.read(run.payload or {})
    current_id = (state.get("tool") or {}).get("approval_id")
    if current_id and current_id != approval_id:
        raise AgentConflict("The pending approval has changed. Review the new operation.")
    if approval is None:
        raise AgentConflict("No matching approval for this run")
    expected = "approved" if approve else "denied"
    if approval.status != "pending":
        if approval.status == expected:
            return run
        raise AgentConflict("Approval was already decided with a different outcome")
    if run.status != "waiting_confirmation" or current_id != approval_id:
        raise AgentConflict("Run is not waiting for approval")
    if approve:
        await require_run_authority(session, run)
    approval.status = "approved" if approve else "denied"
    approval.self_assessment_confirmed = (
        approve and approval.tool == "save_job_analysis" and confirm_self_assessment
    )
    approval.decision_by = user_id
    approval.decided_at = datetime.now(UTC)
    run.confirmation = approval.status
    if approve:
        run.status = "queued"
        run.error_code = None
        await _append(
            session, run, None, "approval.resolved", {"approval_id": approval.id, "approved": True}
        )
    else:
        await _append(
            session, run, None, "approval.resolved", {"approval_id": approval.id, "approved": False}
        )
        await end(session, run, "cancelled", reason="rejected")
    await session.flush()
    return run


async def fail_claim(
    session: AsyncSession, *, claim: AgentClaim, reason: str, retry: bool
) -> None:
    try:
        run = await _lock_claim(session, claim)
    except StaleClaim:
        return
    run.fencing_token += 1
    if retry and (run.payload or {}).get("model_inflight"):
        retry, reason = False, "model_interrupted"
    if retry and _record_retry(run):
        run.status = "interrupted"
        run.error_code = reason
        run.lease_owner = None
        run.lease_until = None
        await _append(session, run, None, "run.interrupted", {"reason": reason})
    else:
        await end(session, run, "failed", reason=reason)


def _record_retry(run: AgentRun) -> bool:
    payload = dict(run.payload or {})
    failures = int(payload.get("retry_failures", max(0, run.attempts - 1))) + 1
    if failures >= run.max_attempts:
        return False
    run.payload = {**payload, "retry_failures": failures}
    return True


async def heartbeat(session: AsyncSession, *, claim: AgentClaim) -> bool:
    result = await session.execute(
        update(AgentRun)
        .where(
            AgentRun.id == claim.run_id,
            AgentRun.fencing_token == claim.fencing_token,
            AgentRun.status == "running",
            AgentRun.lease_owner == claim.owner,
            AgentRun.lease_until > now_seconds(),
        )
        .values(lease_until=now_seconds() + get_settings().agent_lease_seconds)
    )
    return result.rowcount == 1


async def pending_approvals(
    session: AsyncSession, *, user_id: str, limit: int = 50
) -> list[AgentApproval]:
    return list(
        await session.scalars(
            select(AgentApproval)
            .join(AgentRun, AgentRun.id == AgentApproval.run_id)
            .where(
                AgentApproval.user_id == user_id, AgentApproval.status == "pending",
                AgentRun.user_id == user_id, AgentRun.status == "waiting_confirmation",
            )
            .order_by(AgentApproval.created_at)
            .limit(limit)
        )
    )


def lease_deadline(seconds: int) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=seconds)
