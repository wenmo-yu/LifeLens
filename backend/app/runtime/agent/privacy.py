"""Remove account-owned records and invalidate Agent data derived from old evidence."""

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent import (
    AgentApproval,
    AgentArtifact,
    AgentMessage,
    AgentRuntimeSlot,
    AgentSession,
    AgentToolLedger,
    AgentToolResult,
)
from app.models.mcp_connector import AgentMcpConnector
from app.models.multi import TERMINAL_TASK_STATES, AgentTask, AgentTaskBudgetUse, AgentTeamMessage
from app.models.notification import AgentNotificationRead
from app.models.role import AgentRole
from app.models.run import TERMINAL, AgentRun, RunEvent
from app.models.schedule import AgentSchedule, AgentScheduleOccurrence


def account_rows(user_id: str):
    sessions = select(AgentSession.id).where(AgentSession.user_id == user_id)
    runs = select(AgentRun.id).where(AgentRun.user_id == user_id)
    tasks = select(AgentTask.id).where(AgentTask.user_id == user_id)
    teams = select(AgentTask.team_id).where(AgentTask.user_id == user_id)
    return [
        (AgentRuntimeSlot, AgentRuntimeSlot.session_id.in_(sessions)
         | AgentRuntimeSlot.run_id.in_(runs)),
        (AgentTeamMessage, AgentTeamMessage.team_id.in_(teams)),
        (AgentTaskBudgetUse, AgentTaskBudgetUse.task_id.in_(tasks)),
        *((record, record.user_id == user_id) for record in (
            AgentMessage, AgentArtifact, AgentApproval, AgentToolLedger, AgentToolResult,
            AgentTask, AgentScheduleOccurrence, AgentSchedule, AgentRole,
            AgentNotificationRead, AgentMcpConnector, AgentSession,
        )),
    ]


async def delete_account_records(session: AsyncSession, user_id: str) -> dict[str, int]:
    counts = {}
    for record, owned in account_rows(user_id):
        counts[record.__tablename__] = await session.scalar(
            select(func.count()).select_from(record).where(owned)
        )
        await session.execute(delete(record).where(owned))
    return counts


async def redact_old_evidence(
    session: AsyncSession, user_id: str, epoch: int, original: str,
) -> None:
    for statement in evidence_redactions(user_id, epoch, original):
        await session.execute(statement)


async def redact_personal_sources(
    session: AsyncSession, owner: str, selection_field: str, source_ids: set[str],
) -> None:
    runs = await session.scalars(select(AgentRun).where(
        AgentRun.user_id == owner, AgentRun.executor_kind == "agent",
        AgentRun.payload["personal_snapshot"].as_string().is_not(None),
    ).order_by(AgentRun.id).with_for_update())
    matched = [
        row for row in runs
        if source_ids.intersection((row.payload.get("personal_selection") or {})
                                   .get(selection_field, []))
    ]
    if not matched:
        return
    affected = {row.id for row in matched}
    legacy_sessions = {
        row.session_id for row in matched if not row.payload.get("personal_history_confined")
    }
    if legacy_sessions:
        await session.execute(update(AgentSession).where(
            AgentSession.user_id == owner, AgentSession.id.in_(legacy_sessions),
        ).values(context_memory=None))
    await session.execute(update(AgentMessage).where(
        AgentMessage.user_id == owner, AgentMessage.run_id.in_(affected),
    ).values(content="[内容已随关联个人资料清除]", citations=[]))
    await session.execute(update(RunEvent).where(
        RunEvent.user_id == owner, RunEvent.run_id.in_(affected),
    ).values(event_type="privacy.redacted", data={}))
    for model in (AgentApproval, AgentArtifact, AgentToolResult, AgentToolLedger):
        await session.execute(delete(model).where(
            model.user_id == owner, model.run_id.in_(affected),
        ))
    active = AgentRun.status.not_in(TERMINAL)
    await session.execute(update(AgentRun).where(
        AgentRun.user_id == owner, AgentRun.id.in_(affected),
    ).values(
        payload={"personal_snapshot": "redacted", "personal_history_confined": True},
        result=None, upload_bytes=None,
        lease_owner=None, lease_until=None,
        status=case((active, "cancelled"), else_=AgentRun.status),
        error_code=case((active, "inputs_deleted"), else_=AgentRun.error_code),
        fencing_token=case((active, AgentRun.fencing_token + 1), else_=AgentRun.fencing_token),
    ))


def evidence_redactions(user_id: str, epoch: int, original: str = ""):
    runs = select(AgentRun.id).where(
        AgentRun.user_id == user_id, AgentRun.executor_kind == "agent",
        AgentRun.input_epoch < epoch,
    )
    # Admission takes the Run lock before updating its session.
    yield runs.order_by(AgentRun.id).with_for_update()
    # Stored Agent text has no exhaustive evidence lineage. Keep existing
    # conversation and event cursors, and clear the old generation's payloads.
    yield update(AgentSession).where(
        AgentSession.user_id == user_id,
        AgentSession.context_memory["epoch"].as_integer().is_distinct_from(epoch),
    ).values(
        context_memory=None,
    )
    text = original.strip()
    if text:
        yield update(AgentSession).where(
            AgentSession.user_id == user_id, AgentSession.title.contains(text, autoescape=True),
        ).values(title="会话")
    yield update(AgentMessage).where(
        AgentMessage.user_id == user_id,
        AgentMessage.run_id.in_(runs) | AgentMessage.run_id.is_(None),
    ).values(content="[内容已随关联证据清除]", citations=[])
    yield update(RunEvent).where(
        RunEvent.user_id == user_id, RunEvent.run_id.in_(runs),
    ).values(event_type="privacy.redacted", data={})
    for record in (AgentApproval, AgentArtifact, AgentToolResult):
        yield delete(record).where(
            record.user_id == user_id, record.run_id.in_(runs),
        )
    ledger = AgentToolLedger
    old_entries = (ledger.user_id == user_id) & ledger.run_id.in_(runs)
    reviewable = (ledger.tool == "write_workspace_file") & ledger.status.in_(("pending", "unknown"))
    # File intents contain only a relative path, versions, size and grant/fence
    # metadata. Preserve the receipt so users can reconcile a disk effect.
    yield delete(ledger).where(old_entries, ~reviewable)
    yield update(ledger).where(old_entries, reviewable).values(
        status="unknown", error="needs_review", approval_id=None,
    )
    # An external team can have no coordinator Run of its own.
    teams = select(AgentTask.team_id).where(
        AgentTask.user_id == user_id, AgentTask.run_id.in_(runs),
    )
    expert_sessions = select(AgentTask.session_id).where(
        AgentTask.user_id == user_id, AgentTask.run_id.in_(runs), AgentTask.parent_id.is_not(None),
    )
    yield update(AgentSession).where(
        AgentSession.user_id == user_id, AgentSession.id.in_(expert_sessions),
    ).values(title="专家会话")
    yield delete(AgentTeamMessage).where(AgentTeamMessage.team_id.in_(teams))
    # Materialize no task data and keep IDs, status and budget history for readers.
    yield update(AgentTask).where(
        AgentTask.user_id == user_id, AgentTask.team_id.in_(teams),
    ).values(title="已清除的任务", input="", result={})
    yield update(AgentTask).where(
        AgentTask.user_id == user_id, AgentTask.team_id.in_(teams),
        AgentTask.status.not_in(TERMINAL_TASK_STATES),
    ).values(status="cancelled", error="inputs_deleted")
    active = AgentRun.status.not_in(TERMINAL)
    yield update(AgentRun).where(AgentRun.id.in_(runs)).values(
        payload={}, result=None, upload_bytes=None, lease_owner=None, lease_until=None,
        status=case((active, "cancelled"), else_=AgentRun.status),
        error_code=case((active, "inputs_deleted"), else_=AgentRun.error_code),
        fencing_token=case((active, AgentRun.fencing_token + 1), else_=AgentRun.fencing_token),
    )
