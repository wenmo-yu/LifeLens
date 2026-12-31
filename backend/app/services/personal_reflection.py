"""S4 领域服务：周期复盘、可编辑产物、选择性上下文包与受限迁移。

所有统计从权威领域服务读取；模型只生成可编辑草稿的场景不在本切片开放，
本服务提供的是确定性汇总，不编造完成率或情绪趋势。
"""

import hashlib
import json
from calendar import monthrange
from datetime import UTC, date, datetime, time
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_planning import PersonalDecisionModelTask, PersonalPlan, PersonalPlanLog
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.models.personal_reflection import (
    PersonalArtifact,
    PersonalMigrationBatch,
    PersonalReview,
    PersonalReviewFeedback,
    PersonalReviewSchedule,
)
from app.runtime.store import check_write_scope, scope
from app.schemas.personal_record import RecordInput
from app.schemas.personal_reflection import (
    ArtifactEdit,
    ArtifactGenerate,
    ArtifactRead,
    ContextSelection,
    MigrationInput,
    MigrationRead,
    ReviewInput,
    ReviewRead,
    ReviewRevision,
    ReviewScheduleInput,
    ReviewScheduleRead,
)
from app.services import personal_calendar as calendar
from app.services import personal_planning as planning
from app.services import personal_profile as profile
from app.services import personal_source_review as source_review
from app.services import personal_week as weeks

SCHEMA_VERSION = "lifelens-context-1"
# K26: explicit source contract for review snapshots and generated artifacts.
# Legacy rows without this contract are quarantined as legacy_source_unknown by
# migration and never assumed valid from an ID list alone.
SOURCE_CONTRACT = "k26-reflection-sources-v1"
SNAPSHOT_LAYERS = {
    "original_plan": "goals/decisions/plans frozen in the review snapshot",
    "actual_effort_and_outcome": "personal_plan_logs and records (facts)",
    "user_observation": "review.findings authored by the user",
    "model_inference": "model_advice / artifact model_notes (unconfirmed, never formal knowledge)",
    "suggested_adjustment": "review.next_adjustment (user-authored suggestion)",
}
SUPPORTED_MIGRATION_VERSIONS = {"1.0"}
SUPPORTED_MIGRATION_TYPES = {"profile", "evidence", "learning_progress"}
UNSUPPORTED_MIGRATION_TYPES = {
    "job_analyses",
    "career_reports",
    "career_documents",
    "personal_weeks",
    "personal_profile",
    "personal_record_history",
    "runtime",
    "credentials",
}


class ReflectionConflict(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _period_end(rules: calendar.Calendar, period_type: str, start: date) -> date:
    rules.window(start)  # Check supported date bounds for all review types.
    if period_type == "week":
        return rules.require_start(start).week_end - calendar.DAY
    if period_type == "month":
        if start.day != 1:
            raise ValueError("月复盘请选择当月第一天")
        return start.replace(day=monthrange(start.year, start.month)[1])
    if period_type == "year":
        if start.month != 1 or start.day != 1:
            raise ValueError("年复盘请选择一月一日")
        return date(start.year, 12, 31)
    raise ValueError("不支持的复盘周期")


async def _record_evidence(
    db: AsyncSession,
    user_id: str,
    start: date,
    end: date,
    time_zone: str,
    cutoff: datetime | None = None,
) -> tuple[int, list[dict]]:
    zone = ZoneInfo(time_zone)
    lower = datetime.combine(start, time.min, zone).astimezone(UTC)
    upper = datetime.combine(end + calendar.DAY, time.min, zone).astimezone(UTC)
    query = (
        select(
            PersonalRecord.id,
            PersonalRecord.revision,
            PersonalRecordVersion.event_date,
            PersonalRecord.recorded_at,
        )
        .join(
            PersonalRecordVersion,
            and_(
                PersonalRecordVersion.record_id == PersonalRecord.id,
                PersonalRecordVersion.revision == PersonalRecord.revision,
            ),
        )
        .where(
            PersonalRecord.user_id == user_id,
            PersonalRecord.deleted_at.is_(None),
            # K26: historical periods only include records that were already
            # known at the period cutoff; later entries cannot masquerade as
            # knowledge available at the time.
            *([PersonalRecord.recorded_at <= cutoff] if cutoff is not None else []),
            or_(
                PersonalRecordVersion.event_date.between(start, end),
                and_(
                    PersonalRecordVersion.event_date.is_(None),
                    PersonalRecord.recorded_at >= lower,
                    PersonalRecord.recorded_at < upper,
                ),
            ),
        )
    )
    count = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = await db.execute(
        query.order_by(
            PersonalRecord.recorded_at.desc(),
            PersonalRecord.id,
        ).limit(12)
    )
    return count or 0, [
        {
            "id": row.id,
            "revision": row.revision,
            "date": (
                row.event_date
                or (
                    row.recorded_at
                    if row.recorded_at.tzinfo
                    else row.recorded_at.replace(tzinfo=UTC)
                )
                .astimezone(zone)
                .date()
            ).isoformat(),
            "date_basis": "event" if row.event_date else "recorded",
        }
        for row in rows
    ]


async def _chat_insight_snapshot(
    db: AsyncSession,
    user_id: str,
    start: date,
    end: date,
    time_zone: str | None,
) -> list[dict]:
    """Expose confirmed, exportable conversation Findings observed in the period.

    The unified kernel is the only authority. Raw chat text is never copied.
    """
    from app.services.intelligence import legacy_adapter

    return await legacy_adapter.chat_insight_snapshot(
        db, user_id, start, end, time_zone
    )


async def _snapshot(
    db: AsyncSession,
    user_id: str,
    start: date,
    end: date,
    time_zone: str | None = None,
) -> dict:
    rules = await calendar.load(db, user_id)
    time_zone = time_zone or rules.rule_for(start).time_zone
    period_cutoff = datetime.combine(end + calendar.DAY, time.min, ZoneInfo(time_zone))
    cutoff = min(period_cutoff.astimezone(UTC), _now())
    goals, unknown_goals = await planning.goals_before(db, user_id, cutoff)
    pending = await source_review.pending_ids(db, user_id)
    unverified_goals = pending.get("goal", set())
    unknown_goals += sum(item["id"] in unverified_goals for item in goals)
    goals = [item for item in goals if item["id"] not in unverified_goals]
    decisions = [
        item
        for item in await planning.list_decisions(db, user_id)
        if item.created_at.astimezone(ZoneInfo(time_zone)).date() <= end
        and item.id not in pending.get("decision", set())
    ]
    week_starts = rules.intersecting(start, end)
    first_week = week_starts[0]
    # B15：先按窗口在数据库过滤并分页读取，不能取最近 50 条再过滤，
    # 否则跨年复盘会丢失更早的计划与真实投入。
    in_period: list[PersonalPlan] = []
    offset = 0
    while True:
        batch = list(
            await db.scalars(
                select(PersonalPlan)
                .where(
                    PersonalPlan.user_id == user_id,
                    PersonalPlan.deleted_at.is_(None),
                    PersonalPlan.week_start >= first_week,
                    PersonalPlan.week_start <= end,
                )
                .order_by(PersonalPlan.week_start, PersonalPlan.id)
                .limit(500)
                .offset(offset)
            )
        )
        in_period.extend(batch)
        if len(batch) < 500:
            break
        offset += 500
    week_views = [await weeks.read_week(db, user_id, week) for week in week_starts]
    # B313/Z22：复盘陈述按周期结束日与知识截止查询，未来才生效或后来才录入
    # 的陈述不得混入历史。当前状态单列，历史不虚构快照。
    pending_claims = pending.get("claim", set())
    claim_views = await profile.list_claims(db, user_id, valid_at=end, known_at=cutoff)
    historical = end < rules.today(_now())
    unknown_claims = 0
    claims = []
    for item in claim_views:
        if (
            item.privacy_scope != "personal"
            or item.approval_status != "confirmed"
            or item.id in pending_claims
        ):
            continue
        if historical and item.valid_from is None:
            unknown_claims += 1
            continue
        claims.append(
            {
                "id": item.id,
                "revision": item.revision,
                "subject_key": item.subject_key,
                "excerpt": item.excerpt,
                "valid_from": item.valid_from.isoformat() if item.valid_from else None,
                "known_from": item.known_from.isoformat(),
            }
        )
    logs = await db.execute(
        select(PersonalPlanLog, PersonalPlan.week_start)
        .join(
            PersonalPlan,
            PersonalPlan.id == PersonalPlanLog.plan_id,
        )
        .where(
            PersonalPlan.user_id == user_id,
            PersonalPlan.deleted_at.is_(None),
            PersonalPlanLog.user_id == user_id,
            PersonalPlanLog.withdrawn.is_(False),
            PersonalPlanLog.occurred_on.between(start, end),
        )
    )
    # S12/Q14：只有曾激活的计划版本代表真实排期；从未激活的草稿行动不能进入
    # 执行率和行动数量。真实投入仍以日志为准，不因计划状态改变而消失。
    activated_plans = [plan for plan in in_period if plan.was_activated]
    scheduled_ids = {("plan", action["id"]) for plan in activated_plans for action in plan.actions}
    scheduled_ids.update(("week", str(action.id)) for week in week_views for action in week.actions)
    recorded_ids = set()
    completed_ids = set()
    known_minutes = unknown_entries = 0
    results = []
    for log, week_start in logs:
        if log.outcome.strip():
            results.append(
                {
                    "id": log.id,
                    "revision": log.revision,
                    "kind": "plan",
                    "plan_id": log.plan_id,
                    "week": week_start.isoformat(),
                    "date": log.occurred_on.isoformat(),
                }
            )
        identity = ("plan", log.action_id)
        recorded_ids.add(identity)
        if log.completed:
            completed_ids.add(identity)
        known_minutes += log.actual_minutes or 0
        unknown_entries += log.actual_minutes is None
    for week_view in week_views:
        for log in week_view.logs:
            if not start <= log.occurred_on <= end:
                continue
            if log.outcome.strip():
                results.append(
                    {
                        "id": f"{week_view.week_start}:{log.revision}",
                        "revision": log.revision,
                        "kind": "week",
                        "week": week_view.week_start.isoformat(),
                        "date": log.occurred_on.isoformat(),
                    }
                )
            identity = ("week", str(log.action_id))
            recorded_ids.add(identity)
            if log.completed:
                completed_ids.add(identity)
            known_minutes += log.actual_minutes or 0
            unknown_entries += log.actual_minutes is None
    # S14：重排需求使用全域账本，不用普通周计划视图；月/年容量是相交周整周
    # 容量之和，显式标注口径，避免冒充窗口内精确容量。
    ledgers = [await planning.week_ledger_summary(db, user_id, week) for week in week_starts]
    record_count, records = await _record_evidence(db, user_id, start, end, time_zone, cutoff)
    results.sort(key=lambda item: (item["date"], item["id"]), reverse=True)
    summary = {
        "record_count": record_count,
        "reported_outcome_count": len(results),
        "insufficient_data": not (
            goals
            or unknown_goals
            or decisions
            or activated_plans
            or claims
            or record_count
            or any(week.revision > 0 for week in week_views)
        ),
        "goal_count": len(goals) + unknown_goals,
        "goal_state_unknown_count": unknown_goals,
        "decision_count": len(decisions),
        "decided_count": sum(1 for item in decisions if item.selected_option),
        "plan_count": len(in_period),
        "week_plan_count": sum(1 for week in week_views if week.capacity_minutes is not None),
        "week_plan_action_count": sum(len(week.actions) for week in week_views),
        "status_basis": "目标按截止时已知版本；决策为当前状态；投入按发生日统计",
        "activated_plan_count": len(activated_plans),
        "scheduled_plan_count": len({plan.logical_key for plan in activated_plans}),
        "draft_plan_count": len(in_period) - len(activated_plans),
        "active_plan_count": sum(1 for plan in activated_plans if plan.status == "active"),
        "scheduled_action_count": len(scheduled_ids),
        "recorded_action_count": len(recorded_ids),
        "action_count": len(scheduled_ids | recorded_ids),
        "completed_action_count": len(completed_ids),
        "known_actual_minutes": known_minutes,
        "unknown_actual_entries": unknown_entries,
        "count_basis": (
            "排定行动按相交周的每周行动与已启用计划去重统计；"
            "实际投入与完成数按周期内记录计算，时长未知的单列。"
        ),
        "week_capacity_minutes": sum(item.capacity_minutes or 0 for item in week_views),
        "capacity_basis": "相交周窗口的整周容量之和",
        "needs_replan_weeks": sum(1 for item in ledgers if item["needs_replan"]),
        "claim_count": len(claims),
        "claim_unknown_start_count": unknown_claims,
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "generated_at": _now().isoformat(),
        "snapshot_meta": {
            "contract": SOURCE_CONTRACT,
            "known_at": cutoff.isoformat(),
            "valid_from": start.isoformat(),
            "valid_to": end.isoformat(),
            "provenance": "deterministic_snapshot",
            "layers": dict(SNAPSHOT_LAYERS),
            "record_cutoff": "recorded_at <= known_at",
        },
        "goals": goals,
        "goal_state_known_before": cutoff.isoformat(),
        "decisions": [
            {
                "id": item.id,
                "question": item.question,
                "selected_option": item.selected_option,
                "revision": item.revision,
            }
            for item in decisions
        ],
        "plans": [
            {
                "id": item.id,
                "logical_key": item.logical_key,
                "week_start": item.week_start.isoformat(),
                "status": item.status,
                "revision": item.revision,
                "action_count": len(item.actions),
            }
            for item in in_period
        ],
        "claims": claims,
        "record_evidence": records,
        "outcome_evidence": results[:12],
        "chat_insights": await _chat_insight_snapshot(db, user_id, start, end, time_zone),
        "summary": summary,
    }


_REVIEW_INPUT_FIELDS = (
    ("claims", "claim", "revision"),
    ("goals", "goal", "revision"),
    ("decisions", "decision", "revision"),
    ("plans", "plan", "revision"),
    ("record_evidence", "record", "revision"),
    ("chat_insights", "finding", "evidence_revision"),
)
_REVIEW_INPUT_FIELDS_LIST = tuple(field for field, _kind, _version in _REVIEW_INPUT_FIELDS)


def _snapshot_has_inputs(snapshot: dict) -> bool:
    return any(snapshot.get(field) for field in _REVIEW_INPUT_FIELDS_LIST)


async def _register_review_edges(db: AsyncSession, owner: str, row: PersonalReview) -> int:
    """K26: register exact input edges for one immutable review version."""
    from app.services import personal_dependency as dependency

    snapshot = row.input_snapshot or {}
    registered = 0
    for field, kind, version_key in _REVIEW_INPUT_FIELDS:
        for item in snapshot.get(field) or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            version = str(item.get(version_key) or item.get("revision") or 1)
            await dependency.register(
                db, owner, kind, str(item["id"]), version,
                "review", row.id, str(row.revision), "review_input",
                provenance="derived",
            )
            registered += 1
    return registered


async def _review_dependencies_current(
    db: AsyncSession, owner: str, review: ReviewRead,
) -> bool:
    from app.models.personal_dependency import PersonalDependency

    rows = list(await db.scalars(
        select(PersonalDependency).where(
            PersonalDependency.owner_id == owner,
            PersonalDependency.child_kind == "review",
            PersonalDependency.child_id == review.id,
            PersonalDependency.child_version == str(review.revision),
        )
    ))
    if any(row.state != "active" for row in rows):
        return False
    if _snapshot_has_inputs(review.input_snapshot) and not rows:
        return False
    return True


def _review_view(row: PersonalReview) -> ReviewRead:
    return ReviewRead(
        id=row.id,
        revision=row.revision,
        period_type=row.period_type,
        period_start=row.period_start,
        period_end=row.period_end,
        time_zone=row.time_zone,
        input_snapshot=dict(row.input_snapshot),
        summary=dict(row.summary),
        findings=row.findings,
        next_adjustment=row.next_adjustment,
        status=row.status,
        created_at=row.created_at.astimezone(UTC),
    )


async def create_review(db: AsyncSession, user_id: str, data: ReviewInput):
    await check_write_scope(db, user_id)
    rules = await calendar.load(db, user_id)
    end = _period_end(rules, data.period_type, data.period_start)
    existing = await db.scalar(
        select(PersonalReview).where(
            PersonalReview.user_id == user_id,
            PersonalReview.request_key == str(data.request_key),
        )
    )
    if existing is not None:
        if (
            existing.deleted_at is not None
            or existing.period_type != data.period_type
            or existing.period_start != data.period_start
        ):
            raise ReflectionConflict("本次保存请求已用于其他周期")
        return _review_view(existing)
    latest = await db.scalar(
        select(PersonalReview)
        .where(
            PersonalReview.user_id == user_id,
            PersonalReview.period_type == data.period_type,
            PersonalReview.period_start == data.period_start,
        )
        .order_by(PersonalReview.revision.desc())
        .limit(1)
    )
    if latest is not None and latest.deleted_at is None:
        raise ReflectionConflict("该周期已有复盘，请编辑现有复盘")
    window = rules.window(data.period_start)
    first_week = await weeks.read_week(db, user_id, window.week_start)
    time_zone = first_week.time_zone or window.time_zone
    snapshot = await _snapshot(db, user_id, data.period_start, end, time_zone)
    row = PersonalReview(
        id=str(uuid4()),
        user_id=user_id,
        request_key=str(data.request_key),
        period_type=data.period_type,
        period_start=data.period_start,
        period_end=end,
        time_zone=time_zone,
        revision=latest.revision + 1 if latest is not None else 1,
        input_snapshot=snapshot,
        summary=snapshot["summary"],
        findings=data.findings,
        next_adjustment=data.next_adjustment,
        status=data.status,
        created_at=_now(),
    )
    db.add(row)
    await db.flush()
    await _register_review_edges(db, user_id, row)
    await db.flush()
    return _review_view(row)


async def revise_review(db: AsyncSession, user_id: str, review_id: str, data: ReviewRevision):
    await check_write_scope(db, user_id)
    current = await db.scalar(
        select(PersonalReview).where(
            PersonalReview.id == review_id,
            PersonalReview.user_id == user_id,
            PersonalReview.deleted_at.is_(None),
        )
    )
    if current is None:
        raise LookupError("找不到该周期复盘")
    existing = await db.scalar(
        select(PersonalReview).where(
            PersonalReview.user_id == user_id,
            PersonalReview.request_key == str(data.request_key),
        )
    )
    if existing is not None:
        if (
            existing.deleted_at is not None
            or existing.period_type != current.period_type
            or existing.period_start != current.period_start
            or existing.revision != current.revision + 1
            or existing.findings != data.findings
            or existing.next_adjustment != data.next_adjustment
            or existing.input_snapshot.get("submitted_status", existing.status) != data.status
        ):
            raise ReflectionConflict("本次修订请求已用于其他复盘内容")
        return _review_view(existing)
    if current.status == "superseded":
        raise ReflectionConflict("已有更新的复盘版本，请从最新版本继续编辑")
    snapshot = await _snapshot(
        db,
        user_id,
        current.period_start,
        current.period_end,
        current.time_zone,
    )
    snapshot["submitted_status"] = data.status
    current.status = "superseded"
    row = PersonalReview(
        id=str(uuid4()),
        user_id=user_id,
        request_key=str(data.request_key),
        period_type=current.period_type,
        period_start=current.period_start,
        period_end=current.period_end,
        time_zone=current.time_zone,
        revision=current.revision + 1,
        input_snapshot=snapshot,
        summary=snapshot["summary"],
        findings=data.findings,
        next_adjustment=data.next_adjustment,
        status=data.status,
        created_at=_now(),
    )
    db.add(row)
    await db.flush()
    await _register_review_edges(db, user_id, row)
    await db.flush()
    return _review_view(row)


async def list_reviews(db: AsyncSession, user_id: str) -> list:
    rows = await db.scalars(
        select(PersonalReview)
        .where(PersonalReview.user_id == user_id, PersonalReview.deleted_at.is_(None))
        .order_by(PersonalReview.period_start.desc(), PersonalReview.revision.desc())
    )
    return [_review_view(row) for row in rows]


async def read_review(db: AsyncSession, user_id: str, review_id: str):
    row = await db.scalar(
        select(PersonalReview).where(
            PersonalReview.id == review_id,
            PersonalReview.user_id == user_id,
            PersonalReview.deleted_at.is_(None),
        )
    )
    if row is None:
        raise LookupError("找不到该周期复盘")
    return _review_view(row)


async def review_freshness(db: AsyncSession, user_id: str, review_id: str) -> dict:
    review = await read_review(db, user_id, review_id)
    current = await _snapshot(db, user_id, review.period_start, review.period_end, review.time_zone)
    previous = review.input_snapshot
    changed = []
    if review.summary != current["summary"]:
        changed.append("stats")
    for field in (
        "claims",
        "goals",
        "decisions",
        "plans",
        "record_evidence",
        "outcome_evidence",
        "chat_insights",
    ):
        older = {item["id"]: item for item in previous.get(field, [])}
        newer = {item["id"]: item for item in current.get(field, [])}
        if older.keys() != newer.keys() or any(
            any(newer[identifier].get(key) != value for key, value in item.items())
            for identifier, item in older.items()
        ):
            changed.append(field)
    meta = previous.get("snapshot_meta") or {}
    deps_ok = (
        meta.get("contract") == SOURCE_CONTRACT
        and await _review_dependencies_current(db, user_id, review)
    )
    if not deps_ok:
        changed.append("sources")
    return {
        "stale": bool(changed), "changed": changed,
        "source_contract": meta.get("contract"),
        "dependencies_current": deps_ok,
    }


def _artifact_view(row: PersonalArtifact) -> ArtifactRead:
    return ArtifactRead(
        id=row.id,
        artifact_type=row.artifact_type,
        title=row.title,
        version=row.version,
        content=dict(row.content),
        input_manifest=dict(row.input_manifest),
        source_refs=list(row.source_refs),
        privacy_scope=row.privacy_scope,
        status=row.status,
        created_at=row.created_at.astimezone(UTC),
    )


async def require_review_sources(db: AsyncSession, owner: str, review: ReviewRead) -> None:
    meta = review.input_snapshot.get("snapshot_meta") or {}
    if meta.get("contract") != SOURCE_CONTRACT:
        raise ReflectionConflict("该复盘来源未核实（历史未知来源），请基于当前资料创建新版本")
    if not await _review_dependencies_current(db, owner, review):
        raise ReflectionConflict("该复盘的来源已变化，请生成新版本后再使用")
    pending = await source_review.pending_ids(db, owner)
    for kind in ("goal", "decision"):
        used = {item["id"] for item in review.input_snapshot.get(kind + "s", [])}
        if used.intersection(pending.get(kind, set())):
            raise ReflectionConflict("该复盘包含待复核来源，请核对来源或生成新版本")


async def require_review_disclosure(db: AsyncSession, owner: str, review: ReviewRead) -> None:
    """B407：复盘正文与 AI 请求的共同外发门禁。

    复盘中的 findings/next_adjustment 可能来自已撤回用途的陈述；任何把复盘
    交给模型或重新生成产物的入口都先核对当前披露政策，而不是只在下载时检查。
    """
    try:
        await _require_exportable_claims(db, owner, _review_claim_ids(review.input_snapshot))
    except ReflectionConflict as exc:
        raise ReflectionConflict("该复盘含当前不可披露的陈述，请核对来源或重新生成") from exc
    await require_review_sources(db, owner, review)


async def _generate_content(
    db: AsyncSession,
    user_id: str,
    artifact_type: str,
    review,
    privacy_scope: str,
) -> tuple[dict, dict, list[str]]:
    pending = await source_review.pending_ids(db, user_id)
    goal_ids = pending.get("goal", set())
    decision_ids = pending.get("decision", set())
    goals = [item for item in await planning.list_goals(db, user_id) if item.id not in goal_ids]
    decisions = [
        item for item in await planning.list_decisions(db, user_id) if item.id not in decision_ids
    ]
    plans = [
        item
        for item in await planning.list_plans(db, user_id, limit=20)
        if not goal_ids.intersection(item.goal_ids)
    ]
    if review:
        await require_review_disclosure(db, user_id, review)
        snapshot = dict(review.input_snapshot)
    else:
        rules = await calendar.load(db, user_id)
        today = rules.today(_now())
        snapshot = await _snapshot(
            db,
            user_id,
            today - calendar.WEEK,
            today,
            rules.rule_for(today).time_zone,
        )
    claims = [item for item in snapshot.get("claims", []) if item.get("excerpt")]
    source_refs = [item["id"] for item in claims]
    if artifact_type == "personal_manual":
        # S13：个人说明书始终使用当前有效陈述，不复用历史复盘快照。
        spec = await profile.spec_view(db, user_id)
        claims = [
            item.model_dump(mode="json") for item in spec.confirmed if _exportable_claim(item)
        ]
        source_refs = [item["id"] for item in claims]
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _now().isoformat(),
        "artifact_type": artifact_type,
        "review_id": review.id if review else None,
        "review_revision": review.revision if review else None,
        "input_counts": dict(snapshot.get("summary", {})),
        "excluded_categories": ["sensitive", "raw_chat", "credentials", "import_messages"],
        "privacy_scope": privacy_scope,
    }
    lines = [f"# LifeLens {artifact_type}", ""]
    if artifact_type == "personal_manual":
        manifest["inputs"] = [
            {"type": "claim", "id": item["id"], "revision": item["revision"]} for item in claims
        ]
        grouped: dict[str, list[dict]] = {}
        for item in claims:
            grouped.setdefault(str(item.get("subject_key") or "other"), []).append(item)
        lines.append("## 我的特点与当前情况")
        if not grouped:
            lines.append("- 暂无已确认陈述。可先从导入、访谈或手工陈述开始。")
        for subject, items in sorted(grouped.items()):
            lines.append(f"### {subject}")
            for item in items:
                kind = {
                    "fact": "事实",
                    "self_report": "自述",
                    "preference": "偏好",
                    "reflection": "反思",
                    "hypothesis": "假设",
                    "intention": "意向",
                }.get(item.get("kind"), "自述")
                start = item.get("valid_from") or "起始时间未知"
                end = item.get("valid_to") or "当前有效"
                lines.append(f"- {item['excerpt']}（类型：{kind}；{start} 至 {end}）")
        lines.extend(
            [
                "",
                "## 当前目标与未知项",
                "- 目标与约束请结合人生规划查看；起始未知的陈述仍需按上面标注理解。",
                "",
                "说明书仅汇总允许导出的陈述。假设和意向均按类型标注。",
            ]
        )
    elif artifact_type == "life_plan":
        lines.append("## 当前目标")
        if not goals:
            lines.append("- 暂无已登记目标。")
        for item in goals:
            deadline = item.target_date.isoformat() if item.target_date else "无明确期限"
            lines.append(
                f"- {item.title}（{item.status}，优先级 {item.priority}，截止：{deadline}）"
            )
            if item.success_criteria:
                lines.append(f"  - 成功标准：{item.success_criteria}")
            for milestone in item.milestones:
                due = milestone.due_date.isoformat() if milestone.due_date else "日期待定"
                lines.append(f"  - {milestone.stage} · {milestone.title}（{due}）")
                lines.append(f"    - 验收标准：{milestone.expected_outcome}")
                lines.append(f"    - 实际成果：{milestone.actual_outcome or '待记录'}")
        lines.extend(["", "## 已登记的每周执行计划"])
        lines.extend(
            f"- {item.week_start}：{item.status}，行动 {len(item.actions)} 项" for item in plans
        )
        lines.extend(
            [
                "",
                "## 资源与风险",
                "- 容量以本周账本为准；未激活草稿不是实际执行结果。",
                "- 依赖与期限如未满足，以计划校验的冲突提示为准，不由模型承诺可行性。",
            ]
        )
        source_refs = [item.id for item in goals] + [item.id for item in plans]
        manifest["inputs"] = [
            {"type": "goal", "id": item.id, "revision": item.revision} for item in goals
        ] + [
            {"type": "plan", "id": item.id, "revision": item.revision} for item in plans
        ]
    elif artifact_type == "decision_memo":
        lines.append("## 决策备忘")
        if not decisions:
            lines.append("- 暂无已登记决策。")
        for item in decisions:
            lines.append(f"### {item.question}")
            lines.append(f"- 选项：{'、'.join(item.options) if item.options else '未填写'}")
            lines.append(f"- 判断标准：{'、'.join(item.criteria) if item.criteria else '未填写'}")
            lines.append(f"- 选择：{item.selected_option or '尚未决定'}")
            lines.append(f"- 理由：{item.rationale or '未填写'}")
            lines.append(f"- 条件与假设：{item.assumptions or '未填写'}")
            if not item.followups:
                lines.append("- 实际结果：尚未回访。")
            for outcome in item.followups:
                lines.append(f"- {outcome.observed_on} · {outcome.choice}：{outcome.outcome}")
                if outcome.learning:
                    lines.append(f"  - 下次参考：{outcome.learning}")
        source_refs = [item.id for item in decisions]
        manifest["inputs"] = [
            {"type": "decision", "id": item.id, "revision": item.revision}
            for item in decisions
        ]
    elif artifact_type == "review_report":
        summary = snapshot.get("summary", {})
        recorded = (
            f"有日志的行动 {summary['recorded_action_count']} 项"
            if "recorded_action_count" in summary
            else f"行动 {summary.get('action_count', 0)} 项"
        )
        lines.extend(
            [
                f"周期：{snapshot.get('period_start')} 至 {snapshot.get('period_end')}",
                f"多目标计划 {summary.get('plan_count', 0)} 份（含草稿与历史版本）· "
                f"每周计划 {summary.get('week_plan_count', 0)} 份"
                f"（{summary.get('week_plan_action_count', 0)} 项行动）· "
                f"排定行动合计 {summary.get('scheduled_action_count', 0)} 项 · "
                f"{recorded} · "
                f"已完成 {summary.get('completed_action_count', 0)} 项",
                f"已知实际投入 {summary.get('known_actual_minutes', 0)} 分钟 · "
                f"未知投入 {summary.get('unknown_actual_entries', 0)} 条（不计为 0）",
                f"口径：{summary.get('count_basis', '')}",
                "",
                "## 成果与证据",
                f"有结果备注的投入 {summary.get('reported_outcome_count', 0)} 条 · "
                f"周期内个人记录 {summary.get('record_count', 0)} 条。",
                "结果备注与个人记录可在周期复盘中追溯，目标达成请对照成功标准判断。",
                "",
                "## 观察与调整",
                review.findings if review else "尚未填写观察。",
                "",
                review.next_adjustment if review else "尚未填写下一步调整。",
            ]
        )
        if summary.get("insufficient_data"):
            lines.extend(["", "本周期暂无可汇总的记录，资料不足。"])
        source_refs = [item["id"] for item in snapshot.get("plans", [])]
        if review:
            source_refs.append(review.id)
        manifest["inputs"] = [
            {"type": category[:-1], "id": item["id"], "revision": item.get("revision")}
            for category in ("claims", "goals", "decisions", "plans")
            for item in snapshot.get(category, [])
        ]
    manifest["source_ref_count"] = len(source_refs)
    return {"markdown": "\n".join(lines), "sections": artifact_type}, manifest, source_refs


async def preview_context_pack(
    db: AsyncSession,
    user_id: str,
    selection: ContextSelection,
) -> dict:
    lines = ["# LifeLens 选择性上下文包", ""]
    inputs = []
    pending = await source_review.pending_ids(db, user_id)
    if pending.get("goal", set()).intersection(selection.goal_ids) or pending.get(
        "decision", set()
    ).intersection(selection.decision_ids):
        raise ReflectionConflict("所选资料待复核，请打开原条目核对后再导出")
    if selection.claim_ids or selection.claim_versions:
        try:
            claims = await profile.selected_claims(
                db,
                user_id,
                list(dict.fromkeys(selection.claim_ids)),
                "export",
                selection.claim_versions,
            )
        except (LookupError, profile.ClaimError) as exc:
            raise ReflectionConflict("所选陈述已不可用于上下文包") from exc
        for item in claims:
            if not _exportable_claim(item):
                raise ReflectionConflict("所选陈述已不可用于上下文包")
            category = {"hypothesis": " · 假设", "intention": " · 意向"}.get(item.kind, "")
            period = f"有效期：{item.valid_from or '起始未知'} 至 {item.valid_to or '无结束日期'}"
            lines.extend([f"## 个人陈述{category}", item.excerpt, period, ""])
            inputs.append(
                {
                    "type": "claim",
                    "id": item.id,
                    "revision": item.revision,
                    "entity_revision": item.entity_revision,
                    "known_from": item.known_from.isoformat(),
                }
            )
    for goal_id in dict.fromkeys(selection.goal_ids):
        goal = await planning.read_goal(db, user_id, goal_id)
        lines.extend(["## 目标", f"{goal.title}（{goal.status}）", ""])
        inputs.append({"type": "goal", "id": goal.id, "revision": goal.revision})
    if selection.decision_ids:
        decisions = {item.id: item for item in await planning.list_decisions(db, user_id)}
        for decision_id in dict.fromkeys(selection.decision_ids):
            item = decisions.get(decision_id)
            if item is None:
                raise ReflectionConflict("所选决策已不可用于上下文包")
            lines.extend(["## 决策", f"{item.question} → {item.selected_option or '尚未决定'}", ""])
            inputs.append({"type": "decision", "id": item.id, "revision": item.revision})
    if selection.review_id:
        review = await read_review(db, user_id, selection.review_id)
        if review.status != "confirmed":
            raise ReflectionConflict("请选择已确认的复盘")
        await require_review_sources(db, user_id, review)
        await _require_exportable_claims(db, user_id, _review_claim_ids(review.input_snapshot))
        lines.extend(["## 复盘观察", review.findings, ""])
        inputs.append({"type": "review", "id": review.id, "revision": review.revision})
    if not inputs:
        lines.append("未选择任何内容。")
    markdown = "\n".join(lines)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "artifact_type": "context_pack",
        "inputs": inputs,
        "source_ref_count": len(inputs),
        "excluded_categories": ["unselected", "sensitive_claims", "raw_chat", "credentials"],
    }
    serialized = json.dumps([markdown, manifest], ensure_ascii=False, sort_keys=True)
    return {
        "markdown": markdown,
        "input_manifest": manifest,
        "preview_hash": hashlib.sha256(serialized.encode()).hexdigest(),
    }


_ARTIFACT_INPUT_TYPES = {
    "claim", "claims", "goal", "goals", "decision", "decisions", "plan", "plans",
    "review", "record", "records", "career", "ledger", "capacity", "finding", "chat_insight",
}


async def _register_artifact_edges(
    db: AsyncSession, owner: str, artifact_id: str, version: int, manifest: dict,
) -> int:
    """K26: exact input -> artifact-version edges (never inferred from IDs)."""
    from app.services import personal_dependency as dependency

    registered = 0
    seen: set[tuple] = set()
    candidates = list(manifest.get("inputs") or [])
    review_id = manifest.get("review_id")
    if review_id:
        candidates.append({
            "type": "review", "id": review_id,
            "revision": manifest.get("review_revision"),
        })
    for item in candidates:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        kind = str(item.get("type") or "unknown")
        if kind.endswith("s"):
            kind = kind[:-1]
        if kind not in _ARTIFACT_INPUT_TYPES:
            continue
        version_text = str(item.get("revision") or item.get("entity_revision") or "1")
        key = (kind, str(item["id"]), version_text)
        if key in seen:
            continue
        seen.add(key)
        await dependency.register(
            db, owner, kind, key[1], version_text,
            "artifact", artifact_id, str(version), "artifact_input",
            provenance="derived",
        )
        registered += 1
    return registered


async def _artifact_edges_current(
    db: AsyncSession, owner: str, artifact_id: str, version: int,
) -> tuple[bool, bool]:
    """Return (has_edges, all_active)."""
    from app.models.personal_dependency import PersonalDependency

    rows = list(await db.scalars(
        select(PersonalDependency).where(
            PersonalDependency.owner_id == owner,
            PersonalDependency.child_kind == "artifact",
            PersonalDependency.child_id == artifact_id,
            PersonalDependency.child_version == str(version),
        )
    ))
    return bool(rows), all(row.state == "active" for row in rows)


async def generate_artifact(
    db: AsyncSession,
    user_id: str,
    data: ArtifactGenerate,
    *,
    model_notes=None,
):
    await check_write_scope(db, user_id)
    if data.privacy_scope == "sensitive" and data.artifact_type == "context_pack":
        raise ReflectionConflict("上下文包不能标记为敏感范围")
    existing = await db.scalar(
        select(PersonalArtifact).where(
            PersonalArtifact.user_id == user_id,
            PersonalArtifact.id == str(data.request_key),
        )
    )
    if existing is not None:
        raise ReflectionConflict("该产物已存在，请通过编辑创建新版本")
    if data.artifact_type == "context_pack":
        if data.review_id:
            raise ReflectionConflict("请在选择性上下文包的预览中明确选择复盘")
        selection = data.context_selection or ContextSelection()
        preview = await preview_context_pack(db, user_id, selection)
        manifest = preview["input_manifest"]
        if manifest["inputs"] and data.preview_hash != preview["preview_hash"]:
            raise ReflectionConflict("所选内容已变化，请重新预览并确认")
        content = {"markdown": preview["markdown"], "sections": "context_pack"}
        refs = [item["id"] for item in manifest["inputs"]]
        manifest["review_id"] = selection.review_id
    else:
        review = await read_review(db, user_id, data.review_id) if data.review_id else None
        content, manifest, refs = await _generate_content(
            db, user_id, data.artifact_type, review, data.privacy_scope
        )
        if model_notes is not None and review is not None:
            content["markdown"] += "\n\n## AI 观察与待核对建议\n\n" + "\n".join(
                f"- {item}" for item in model_notes.observations + model_notes.next_steps
            )
            manifest["model_assisted"] = True
            manifest["model_inference"] = {
                "field": "model_notes", "confirmed": False,
                "enters_formal_knowledge": False,
                "kind": "model_inference",
                "note": "模型观察与建议仅为待核对产物内容，不自动写入个人知识",
            }
    manifest["source_contract"] = SOURCE_CONTRACT
    manifest["source_provenance"] = "deterministic_snapshot"
    manifest["source_layers"] = dict(SNAPSHOT_LAYERS)
    row = PersonalArtifact(
        version_id=str(uuid4()),
        id=str(data.request_key),
        user_id=user_id,
        artifact_type=data.artifact_type,
        title=data.title,
        version=1,
        content=content,
        input_manifest=manifest,
        source_refs=refs,
        privacy_scope=data.privacy_scope,
        status="draft",
        created_at=_now(),
    )
    db.add(row)
    await db.flush()
    await _register_artifact_edges(db, user_id, row.id, 1, manifest)
    await db.flush()
    return _artifact_view(row)


def _analysis_markdown(artifact_type: str, title: str, result: dict) -> dict:
    lines = [f"# {title}", ""]
    if artifact_type == "ai_personal_manual":
        lines += ["## 已确认事实（来自所选资料，由本地程序生成）", ""]
        for fact in result.get("facts", []):
            if isinstance(fact, dict) and fact.get("text"):
                lines.append(f"- {fact['text']}（来源：{fact.get('source_id', '未指定')}）")
            else:
                lines.append(f"- {fact}")
        if not result.get("facts"):
            lines.append("- 暂无可确认事实")
        lines += ["", "## 有依据的洞察", ""]
        for item in result.get("insights", []):
            lines.append(f"- [{item.get('kind', 'observation')}] {item.get('text', '')}")
            lines.append(f"  - 依据：{'、'.join(item.get('source_ids', [])) or '未指定'}")
            lines.append(f"  - 推理：{item.get('rationale', '')}")
            lines.append(f"  - 不确定：{item.get('uncertainty', '')}")
            if item.get("suggested_action"):
                lines.append(f"  - 下一步：{item['suggested_action']}")
        lines += ["", "## 待补充", ""]
        lines += [f"- {item}" for item in result.get("unknowns", [])] or ["- 暂无单列未知项"]
        return {"markdown": "\n".join(lines), "sections": artifact_type, "structured": result}
    elif artifact_type == "stage_plan":
        if result.get("adopted_title"):
            lines += [
                f"已采纳路线：{result['adopted_title']}（选项 {result.get('adopted_option')}）",
                f"关联周草稿：{result.get('adopted_plan_id', '未关联')}",
                f"分析周：{result.get('adopted_week', '未指定')}",
                "",
            ]
        for option in result.get("options", []):
            marker = (
                "（已采纳）" if option.get("title") == result.get("adopted_title") else "（备选）"
            )
            lines += ["", f"## {option.get('title', '未命名路线')}{marker}", ""]
            lines.append(f"重点：{option.get('focus', '')}")
            for milestone in option.get("milestones", []):
                when = milestone.get("due_week") or "时间待定"
                title = milestone.get("title", "")
                outcome = milestone.get("outcome", "")
                lines.append(f"- 里程碑（{when}）：{title} · {outcome}")
            lines.append(f"取舍：{option.get('tradeoff', '')}")
            lines.append(f"假设：{'；'.join(option.get('assumptions', [])) or '未列明'}")
            lines.append(f"风险：{'；'.join(option.get('risks', [])) or '未列明'}")
            lines.append(f"当前周校验：{option.get('feasibility', 'needs_input')}")
            for action in option.get("first_week_actions", []):
                title = action.get("title", "")
                minutes = action.get("minutes", 0)
                lines.append(f"- 本周候选：{title} · {minutes} 分钟")
            lines.append(f"未知：{'；'.join(option.get('unknowns', [])) or '未列明'}")
    else:
        for path in result.get("paths", []):
            lines += ["", f"## {path.get('title', '未命名路径')}", ""]
            for key, label in (
                ("benefits", "收益"),
                ("costs", "代价"),
                ("reversibility", "可逆性"),
                ("opportunity_cost", "机会成本"),
                ("next_step", "下一步"),
            ):
                if path.get(key):
                    lines.append(f"- {label}：{path[key]}")
            for field in ("preconditions", "risks", "missing_info"):
                if path.get(field):
                    lines.append(f"- {field}：{'；'.join(path[field])}")
        if result.get("recommendation"):
            lines += ["", "## 说明", result["recommendation"]]
    lines += ["", "## 待补充", ""]
    lines += [f"- {item}" for item in result.get("unknowns", [])] or ["- 暂无单列未知项"]
    return {"markdown": "\n".join(lines), "sections": artifact_type, "structured": result}


async def create_analysis_artifact(
    db: AsyncSession,
    user_id: str,
    *,
    request_key: str,
    artifact_type: str,
    title: str,
    result: dict,
    inputs: dict,
    privacy_scope: str = "personal",
):
    """B407/T43：把模型结构化结果保存为带 typed 依赖的版本化产物。"""
    await check_write_scope(db, user_id)
    existing = await db.scalar(
        select(PersonalArtifact).where(
            PersonalArtifact.user_id == user_id,
            PersonalArtifact.id == request_key,
        )
    )
    if existing is not None:
        raise ReflectionConflict("该产物已存在，请通过编辑创建新版本")
    typed: list[dict] = []
    for field, kind in (
        ("records", "record"),
        ("claims", "claim"),
        ("goals", "goal"),
        ("decisions", "decision"),
        ("career", "career"),
    ):
        for item in inputs.get(field, []):
            if isinstance(item, dict) and "id" in item:
                typed.append(
                    {
                        "type": kind,
                        "id": str(item["id"]),
                        "revision": item.get("revision"),
                        "purpose": item.get("purpose"),
                        "label": str(item.get("label") or ""),
                    }
                )
    ledger = inputs.get("ledger") or {}
    if ledger:
        typed.append({"type": "ledger", "id": "ledger", "revision": ledger.get("revision")})
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "artifact_type": artifact_type,
        "generated_at": _now().isoformat(),
        "inputs": typed,
        "source_ref_count": len(typed),
        "model_assisted": True,
        "unknowns": list(result.get("unknowns") or []),
        "coverage": {
            kind: sum(1 for item in typed if item["type"] == kind)
            for kind in {item["type"] for item in typed}
        },
        "source_contract": SOURCE_CONTRACT,
        "source_provenance": "model_assisted_analysis",
        "model_inference": {
            "field": "content.structured",
            "confirmed": False,
            "enters_formal_knowledge": False,
            "kind": "model_inference",
            "note": "模型生成的观察、假设和建议仅为待核对产物内容，不自动写入个人知识",
        },
    }
    row = PersonalArtifact(
        version_id=str(uuid4()),
        id=request_key,
        user_id=user_id,
        artifact_type=artifact_type,
        title=title,
        version=1,
        content=_analysis_markdown(artifact_type, title, result),
        input_manifest=manifest,
        source_refs=[item["id"] for item in typed],
        privacy_scope=privacy_scope,
        status="draft",
        created_at=_now(),
    )
    db.add(row)
    await db.flush()
    await _register_artifact_edges(db, user_id, row.id, 1, manifest)
    await db.flush()
    return _artifact_view(row)


async def edit_artifact(db: AsyncSession, user_id: str, artifact_id: str, data: ArtifactEdit):
    await check_write_scope(db, user_id)
    current = await db.scalar(
        select(PersonalArtifact)
        .where(
            PersonalArtifact.id == artifact_id,
            PersonalArtifact.user_id == user_id,
            PersonalArtifact.deleted_at.is_(None),
        )
        .order_by(PersonalArtifact.version.desc())
    )
    if current is None:
        raise LookupError("找不到该产物")
    manifest = dict(current.input_manifest or {})
    has_edges, edges_active = await _artifact_edges_current(
        db, user_id, artifact_id, current.version,
    )
    if has_edges and not edges_active:
        manifest["lineage_invalidated"] = True
    manifest["edited_from_version"] = current.version
    manifest["edited_by_user"] = True
    row = PersonalArtifact(
        version_id=str(uuid4()),
        id=artifact_id,
        user_id=user_id,
        artifact_type=current.artifact_type,
        title=data.title or current.title,
        version=current.version + 1,
        content=dict(data.content),
        input_manifest=manifest,
        source_refs=list(current.source_refs),
        privacy_scope=current.privacy_scope,
        status="confirmed",
        created_at=_now(),
    )
    db.add(row)
    await db.flush()
    if manifest.get("source_contract") == SOURCE_CONTRACT and not manifest.get(
        "lineage_invalidated"
    ):
        await _register_artifact_edges(
            db, user_id, row.id, row.version, manifest,
        )
        await db.flush()
    return _artifact_view(row)


async def list_artifacts(db: AsyncSession, user_id: str) -> list:
    rows = await db.scalars(
        select(PersonalArtifact)
        .where(PersonalArtifact.user_id == user_id, PersonalArtifact.deleted_at.is_(None))
        .order_by(PersonalArtifact.created_at.desc(), PersonalArtifact.version.desc())
    )
    return [_artifact_view(row) for row in rows]


async def read_artifact(
    db: AsyncSession,
    user_id: str,
    artifact_id: str,
    version: int | None = None,
):
    query = select(PersonalArtifact).where(
        PersonalArtifact.id == artifact_id,
        PersonalArtifact.user_id == user_id,
        PersonalArtifact.deleted_at.is_(None),
    )
    if version is not None:
        query = query.where(PersonalArtifact.version == version)
    row = await db.scalar(query.order_by(PersonalArtifact.version.desc()))
    if row is None:
        raise LookupError("找不到该产物版本")
    return _artifact_view(row)


def _exportable_claim(claim) -> bool:
    return claim.privacy_scope == "personal" and profile.allows_purpose(claim, "export")


def _review_claim_ids(snapshot: dict) -> set[str]:
    ids = {
        str(item["id"])
        for item in snapshot.get("claims", [])
        if isinstance(item, dict) and "id" in item
    }
    ids |= {
        str(item["claim_id"])
        for item in snapshot.get("chat_insights", [])
        if isinstance(item, dict) and item.get("claim_id")
    }
    return ids


async def _require_exportable_claims(db, owner: str, required: set[str], legacy_refs=()) -> None:
    reference_ids = required | set(legacy_refs)
    if not reference_ids:
        return
    claims = (
        await db.scalars(
            select(PersonalClaim).where(
                PersonalClaim.user_id == owner,
                PersonalClaim.id.in_(reference_ids),
                PersonalClaim.deleted_at.is_(None),
            )
        )
    ).all()
    if not required <= {claim.id for claim in claims} or any(
        not _exportable_claim(claim) for claim in claims
    ):
        raise ReflectionConflict("此版本含不可导出的陈述，请用当前资料重新生成")
    pending = await db.scalar(
        select(PersonalClaimVersion.claim_id)
        .where(
            PersonalClaimVersion.user_id == owner,
            PersonalClaimVersion.claim_id.in_(reference_ids),
            PersonalClaimVersion.known_to.is_(None),
            PersonalClaimVersion.approval_status == "proposed",
        )
        .limit(1)
    )
    if pending is not None:
        raise ReflectionConflict("该版本包含待复核陈述，请核对来源或重新生成")


async def check_artifact_export(db: AsyncSession, user_id: str, artifact) -> None:
    """B309/Z15/Z16: verify the *current* disclosure of every dependency.

    Historical text may be kept, but re-export must walk typed dependencies
    recursively (review -> claims/goals/decisions/records), not only direct IDs.
    Legacy source references are checked when their entity type can be resolved.
    """
    manifest = artifact.input_manifest or {}
    if manifest.get("source_contract") != SOURCE_CONTRACT:
        raise ReflectionConflict(
            "该历史产物来源未核实（来源不明），不能仅凭标识列表判断有效；请基于当前资料重新生成"
        )
    if manifest.get("lineage_invalidated"):
        raise ReflectionConflict("该产物基于已失效的来源版本，请基于当前资料重新生成")
    has_edges, edges_active = await _artifact_edges_current(
        db, user_id, artifact.id, artifact.version,
    )
    has_inputs = _snapshot_has_inputs(manifest) or bool(manifest.get("review_id")) or bool(
        artifact.source_refs
    )
    if has_inputs and (not has_edges or not edges_active):
        raise ReflectionConflict("该产物引用的来源已变化或依赖缺失，请重新生成")
    inputs = [
        item
        for item in manifest.get("inputs", [])
        if isinstance(item, dict) and "id" in item
    ]
    typed: dict[str, set[str]] = {}
    for item in inputs:
        kind = str(item.get("type") or "unknown")
        if kind in {"claims", "goals", "decisions", "plans"}:
            kind = kind[:-1]
        typed.setdefault(kind, set()).add(str(item["id"]))
    for identifier in artifact.source_refs or []:
        typed.setdefault("unknown", set()).add(str(identifier))

    pending = await source_review.pending_ids(db, user_id)
    claim_ids: set[str] = set(typed.get("claim", set()))
    review_ids = set(typed.get("review", set()))
    if review_id := artifact.input_manifest.get("review_id"):
        review_ids.add(str(review_id))

    # Expand selected reviews into their authoritative snapshot dependencies.
    for review_id in review_ids:
        row = await db.scalar(
            select(PersonalReview).where(
                PersonalReview.id == review_id,
                PersonalReview.user_id == user_id,
                PersonalReview.deleted_at.is_(None),
            )
        )
        if row is None:
            raise ReflectionConflict("此版本引用的复盘已撤回，请重新生成")
        snapshot = row.input_snapshot or {}
        for category in ("claims", "goals", "decisions", "plans"):
            for item in snapshot.get(category, []):
                if isinstance(item, dict) and "id" in item:
                    key = "claim" if category == "claims" else category[:-1]
                    typed.setdefault(key, set()).add(str(item["id"]))
        claim_ids |= _review_claim_ids(snapshot)

    # Every pending dependency blocks re-export, after expansion.
    for kind, ids in typed.items():
        pending_kind = kind if kind in {"goal", "decision", "record", "career"} else None
        if pending_kind and ids.intersection(pending.get(pending_kind, set())):
            raise ReflectionConflict("该版本包含待复核来源，请核对来源或重新生成")
    if artifact.source_refs:
        all_refs = {rid for ids in typed.values() for rid in ids}
        if any(all_refs.intersection(ids) for ids in pending.values()):
            raise ReflectionConflict("该版本包含待复核来源，请核对来源或重新生成")

    # Any source_ref that is actually a claim must still be exportable now.
    # This also catches legacy artifacts whose manifest omits a claim but whose
    # source_refs were extended; review/plan/decision ids never match the claim
    # table, so they are safely ignored here.
    await _require_exportable_claims(db, user_id, claim_ids, artifact.source_refs)


def render_artifact(artifact, export_format: str) -> tuple[str, str]:
    if export_format == "json":
        content = json.dumps(artifact.model_dump(mode="json"), ensure_ascii=False, indent=2)
        return content, "application/json"
    markdown = artifact.content.get("markdown")
    if not isinstance(markdown, str) or not markdown.strip():
        raise ReflectionConflict("该产物没有可导出的 Markdown 正文")
    return markdown + "\n", "text/markdown; charset=utf-8"


async def forget_artifact(db: AsyncSession, user_id: str, artifact_id: str) -> None:
    await check_write_scope(db, user_id)
    rows = await db.scalars(
        select(PersonalArtifact).where(
            PersonalArtifact.id == artifact_id,
            PersonalArtifact.user_id == user_id,
        )
    )
    if not rows:
        raise LookupError("找不到该产物")
    for row in rows:
        row.deleted_at = _now()
        row.title = ""
        row.content = {}
        row.input_manifest = {}
        row.source_refs = []


def _migration_view(row: PersonalMigrationBatch) -> MigrationRead:
    return MigrationRead(
        id=row.id,
        status=row.status,
        source_schema_version=row.source_schema_version,
        source_hash=row.source_hash,
        summary=dict(row.summary),
        mapping={
            kind: [
                {key: value for key, value in entry.items() if key != "record_body"}
                for entry in entries
            ]
            for kind, entries in row.mapping.items()
        },
        created_at=row.created_at.astimezone(UTC),
    )


def _analyze_migration(payload: dict, requested_version: str) -> tuple[dict, dict, str]:
    version = str(requested_version or payload.get("schema_version") or "")
    if version not in SUPPORTED_MIGRATION_VERSIONS:
        raise ReflectionConflict(f"不支持的导出版本：{version or '未知'}")
    source_version = str(payload.get("schema_version") or version)
    if source_version != version:
        raise ReflectionConflict("请求版本与导出文件版本不一致")
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    summary = {"supported": {}, "skipped": {}, "unsupported_types": [], "missing_fields": []}
    mapping: dict[str, list[dict]] = {}
    for item_type in SUPPORTED_MIGRATION_TYPES:
        rows = payload.get(item_type) or []
        if not isinstance(rows, list):
            raise ReflectionConflict(f"{item_type} 必须是数组")
        valid = []
        invalid = 0
        for item in rows:
            if not isinstance(item, dict) or not item.get("id"):
                invalid += 1
                continue
            if item_type == "profile" and not item.get("name"):
                invalid += 1
                continue
            if item_type == "evidence" and not item.get("content"):
                invalid += 1
                continue
            if item_type == "learning_progress" and not item.get("skill"):
                invalid += 1
                continue
            try:
                body = RecordInput(body=_migration_body(item_type, item)).body
            except ValidationError:
                invalid += 1
                continue
            valid.append(
                {
                    "source_id": str(item["id"]),
                    "target_key": str(
                        uuid5(NAMESPACE_URL, f"lifelens:migration:{item_type}:{item['id']}")
                    ),
                    "target_type": "personal_record",
                    "record_body": body,
                }
            )
        summary["supported"][item_type] = len(valid)
        if invalid:
            summary["missing_fields"].append(f"{item_type}: {invalid}")
        mapping[item_type] = valid
    for key in payload:
        if key in UNSUPPORTED_MIGRATION_TYPES or (
            key not in SUPPORTED_MIGRATION_TYPES and key != "schema_version"
        ):
            summary["unsupported_types"].append(key)
    summary["unsupported_types"] = sorted(set(summary["unsupported_types"]))
    summary["skipped"] = {
        name: len(payload[name])
        for name in summary["unsupported_types"]
        if isinstance(payload.get(name), list)
    }
    return summary, mapping, digest


async def preview_migration(db: AsyncSession, user_id: str, data: MigrationInput):
    await check_write_scope(db, user_id)
    summary, mapping, digest = _analyze_migration(data.payload, data.schema_version)
    existing = await db.scalar(
        select(PersonalMigrationBatch).where(
            PersonalMigrationBatch.user_id == user_id,
            PersonalMigrationBatch.request_key == str(data.request_key),
        )
    )
    if existing:
        if existing.source_hash != digest or existing.source_schema_version != data.schema_version:
            raise ReflectionConflict("同一次迁移请求不能用于不同内容")
        if existing.status == "preview" and any(
            "record_body" not in entry and not entry.get("withdrawn")
            for entries in existing.mapping.values()
            for entry in entries
        ):
            tombstones = {
                entry["target_key"]: entry
                for entries in existing.mapping.values()
                for entry in entries
                if entry.get("withdrawn")
            }
            existing.mapping = {
                kind: [tombstones.get(entry["target_key"], entry) for entry in entries]
                for kind, entries in mapping.items()
            }
            await db.flush()
        return _migration_view(existing)
    deleted = set(
        await db.scalars(
            select(PersonalRecord.request_key).where(
                PersonalRecord.user_id == user_id,
                PersonalRecord.deleted_at.is_not(None),
            )
        )
    )
    if any(entry["target_key"] in deleted for entries in mapping.values() for entry in entries):
        raise ReflectionConflict("导出含已撤回记录，请先从待迁移资料中排除")
    row = PersonalMigrationBatch(
        id=str(uuid4()),
        user_id=user_id,
        request_key=str(data.request_key),
        source_schema_version=data.schema_version,
        source_hash=digest,
        summary=summary,
        mapping=mapping,
        status="preview",
        created_at=_now(),
    )
    db.add(row)
    await db.flush()
    return _migration_view(row)


def _migration_body(item_type: str, item: dict) -> str:
    if item_type == "profile":
        return f"迁移自 CareerLens 档案：{item.get('category') or '未分类'} / {item['name']}"
    if item_type == "evidence":
        source = item.get("source_name") or "未命名来源"
        return f"迁移自 CareerLens 资料：{source}\n\n{item['content']}"
    hours = item.get("actual_hours")
    history = "历史工时未填写" if hours is None else f"历史工时 {hours} 小时"
    return (
        f"迁移自 CareerLens 学习进度：{item.get('skill')}（{item.get('status', '状态未知')}）；"
        f"{history}，仅作展示，未计入周容量"
    )


async def commit_migration(db: AsyncSession, user_id: str, batch_id: str):
    from app.services import personal_record as records

    await check_write_scope(db, user_id)
    row = await db.get(PersonalMigrationBatch, batch_id)
    if row is None or row.user_id != user_id or row.deleted_at is not None:
        raise LookupError("找不到该迁移预览")
    if row.status == "committed":
        return _migration_view(row)
    created = 0
    committed_mapping: dict[str, list[dict]] = {}
    for item_type, entries in row.mapping.items():
        committed_mapping[item_type] = []
        for entry in entries:
            if entry.get("withdrawn"):
                committed_mapping[item_type].append(entry)
                continue
            if "record_body" not in entry:
                raise ReflectionConflict("请用原导出文件重新生成迁移预览")
            payload = RecordInput(body=entry["record_body"], event_date=None)
            existing = await db.scalar(
                select(PersonalRecord).where(
                    PersonalRecord.user_id == user_id,
                    PersonalRecord.request_key == entry["target_key"],
                )
            )
            result = await records.create_record(db, user_id, entry["target_key"], payload)
            if existing is None:
                created += 1
            target_entry = {key: value for key, value in entry.items() if key != "record_body"}
            target_entry["target_id"] = str(result.id)
            committed_mapping[item_type].append(target_entry)
    row.mapping = committed_mapping
    row.status = "committed"
    row.summary = {**row.summary, "committed_count": created}
    await db.flush()
    return _migration_view(row)


async def list_migrations(db: AsyncSession, user_id: str) -> list:
    rows = await db.scalars(
        select(PersonalMigrationBatch)
        .where(
            PersonalMigrationBatch.user_id == user_id,
            PersonalMigrationBatch.deleted_at.is_(None),
        )
        .order_by(PersonalMigrationBatch.created_at.desc())
    )
    return [_migration_view(row) for row in rows]


async def withdraw_migration_record(
    db: AsyncSession,
    user_id: str,
    record_id: str,
    request_key: str,
) -> None:
    batches = await db.scalars(
        select(PersonalMigrationBatch).where(
            PersonalMigrationBatch.user_id == user_id,
            PersonalMigrationBatch.deleted_at.is_(None),
        )
    )
    for batch in batches:
        mapping = {
            kind: [
                {
                    "source_id": entry["source_id"],
                    "target_key": entry["target_key"],
                    "withdrawn": True,
                }
                if entry.get("target_id") == record_id or entry.get("target_key") == request_key
                else entry
                for entry in entries
            ]
            for kind, entries in batch.mapping.items()
        }
        if mapping != batch.mapping:
            batch.mapping = mapping


async def export_reflection_data(db: AsyncSession, user_id: str) -> list[dict]:
    models = (
        PersonalReview, PersonalArtifact, PersonalMigrationBatch,
        PersonalReviewFeedback,
    )
    result = {}
    for model in models:
        rows = await db.scalars(
            select(model).where(
                model.user_id == user_id,
                model.deleted_at.is_(None),
            )
        )
        result[model.__tablename__] = [
            {column.name: getattr(row, column.name) for column in model.__table__.columns}
            for row in rows
        ]
    schedules = await db.scalars(
        select(PersonalReviewSchedule).where(PersonalReviewSchedule.user_id == user_id)
    )
    result[PersonalReviewSchedule.__tablename__] = [
        {
            column.name: getattr(row, column.name)
            for column in PersonalReviewSchedule.__table__.columns
            if column.name != "model_grant"
        }
        for row in schedules
    ]
    return [result]


async def withdraw_projections(db: AsyncSession, user_id: str, source_ids: set[str]) -> None:
    """Remove saved projections under the caller's account write lock."""
    if not source_ids:
        return
    reviews = list(
        await db.scalars(select(PersonalReview).where(PersonalReview.user_id == user_id))
    )
    review_ids = {
        row.id
        for row in reviews
        if any(
            isinstance(item, dict) and item.get("id") in source_ids
            for field in (
                "claims",
                "goals",
                "decisions",
                "plans",
                # K12: a review snapshot that cites the erased record or one of
                # its generated outcomes/insights contains derived text from it;
                # it is purged as a whole, not merely stripped of the id.
                "record_evidence",
                "outcome_evidence",
                "chat_insights",
            )
            for item in (row.input_snapshot.get(field) or [])
        )
    }
    artifacts = await db.scalars(
        select(PersonalArtifact).where(PersonalArtifact.user_id == user_id)
    )
    artifact_ids = {
        row.id
        for row in artifacts
        if source_ids.intersection(row.source_refs or [])
        or row.input_manifest.get("review_id") in review_ids
    }
    now = _now()
    if review_ids:
        await db.execute(
            delete(PersonalDecisionModelTask).where(
                PersonalDecisionModelTask.user_id == user_id,
                PersonalDecisionModelTask.decision_id.in_(review_ids),
                PersonalDecisionModelTask.operation.in_(
                    (
                        "review_analysis",
                        "scheduled_review_analysis",
                    )
                ),
            )
        )
        await db.execute(
            update(PersonalReview)
            .where(
                PersonalReview.user_id == user_id,
                PersonalReview.id.in_(review_ids),
            )
            .values(deleted_at=now, input_snapshot={}, summary={}, findings="", next_adjustment="")
        )
    if artifact_ids:
        await db.execute(
            update(PersonalArtifact)
            .where(
                PersonalArtifact.user_id == user_id,
                PersonalArtifact.id.in_(artifact_ids),
            )
            .values(deleted_at=now, title="", content={}, input_manifest={}, source_refs=[])
        )


async def purge_reflection(db: AsyncSession, user_id: str) -> None:
    for model in (
        PersonalArtifact,
        PersonalReview,
        PersonalMigrationBatch,
        PersonalReviewSchedule,
        PersonalReviewFeedback,
    ):
        await db.execute(delete(model).where(model.user_id == user_id))


def _schedule_view(row: PersonalReviewSchedule) -> ReviewScheduleRead:
    from app.services.personal_review_model import authorized_until

    return ReviewScheduleRead(
        id=row.id,
        period_type=row.period_type,
        period_start=row.period_start,
        status=row.status,
        model_authorized_until=authorized_until(row),
    )


async def save_review_schedule(
    db: AsyncSession, user_id: str, data: ReviewScheduleInput
) -> ReviewScheduleRead:
    from app.services.personal_review_model import clear_grant

    await check_write_scope(db, user_id)
    row = await db.scalar(
        select(PersonalReviewSchedule).where(
            PersonalReviewSchedule.user_id == user_id,
            PersonalReviewSchedule.period_type == data.period_type,
        )
    )
    rules = await calendar.load(db, user_id)
    start = data.period_start
    if row is not None and row.period_start == start and data.period_type == "week":
        start = rules.window(start).week_start
    try:
        _period_end(rules, data.period_type, start)
    except ValueError as exc:
        raise ReflectionConflict(str(exc)) from exc
    now = _now()
    if row is None:
        row = PersonalReviewSchedule(
            id=str(uuid4()),
            user_id=user_id,
            period_type=data.period_type,
            period_start=start,
            status=data.status,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    else:
        if row.period_start != start or row.status != data.status:
            await clear_grant(db, row)
        row.period_start = start
        row.status = data.status
        row.updated_at = now
    await db.flush()
    return _schedule_view(row)


async def list_review_schedules(db: AsyncSession, user_id: str) -> list[ReviewScheduleRead]:
    from app.services.personal_review_model import OPERATION

    rows = await db.scalars(
        select(PersonalReviewSchedule)
        .where(PersonalReviewSchedule.user_id == user_id)
        .order_by(PersonalReviewSchedule.period_type)
    )
    task = PersonalDecisionModelTask
    schedules = []
    for row in rows:
        view = _schedule_view(row)
        view.latest_model_status = await db.scalar(
            select(task.status)
            .where(
                task.user_id == user_id,
                task.operation == OPERATION,
                task.selection["schedule_id"].as_string() == row.id,
            )
            .order_by(task.created_at.desc(), task.id.desc())
            .limit(1)
        )
        schedules.append(view)
    return schedules


def _complete_period(
    rules: calendar.Calendar,
    schedule: PersonalReviewSchedule,
    today: date,
) -> date | None:
    earliest = schedule.period_start
    if schedule.period_type == "week":
        start = rules.window(rules.window(today).week_start - calendar.DAY).week_start
        earliest = rules.window(earliest).week_start
    elif schedule.period_type == "month":
        start = (today.replace(day=1) - calendar.DAY).replace(day=1)
    else:
        start = date(today.year - 1, 1, 1)
    return start if start >= earliest else None


async def _trigger_schedule(
    db: AsyncSession,
    candidate: PersonalReviewSchedule,
    now: datetime,
    today: date | None,
) -> ReviewScheduleRead | None:
    from app.services import personal_review_model

    owner = candidate.user_id
    rules = await calendar.load(db, owner)
    if _complete_period(rules, candidate, today or rules.today(now)) is None:
        return None
    expected_start = candidate.period_start
    # Same lock order as preference changes and schedule writes. Recheck after acquiring it.
    try:
        async with db.begin_nested():
            await scope(db, owner)
            row = await db.get(
                PersonalReviewSchedule, candidate.id, with_for_update=True, populate_existing=True
            )
            if row is None or row.status != "active" or row.period_start != expected_start:
                return None
            rules = await calendar.load(db, owner)
            start = _complete_period(rules, row, today or rules.today(now))
            if start is None:
                return None
            request_key = uuid5(
                NAMESPACE_URL,
                f"lifelens:review-schedule:{row.user_id}:{row.period_type}:{start}",
            )
            try:
                created = await create_review(
                    db,
                    row.user_id,
                    ReviewInput(
                        request_key=request_key,
                        period_type=row.period_type,  # type: ignore[arg-type]
                        period_start=start,
                        findings=personal_review_model.PERIOD_DRAFT,
                        status="draft",
                    ),
                )
                await personal_review_model.queue(db, row, created.id)
            except ReflectionConflict as exc:
                if "该周期已有复盘" not in str(exc):
                    raise
            row.period_start = _period_end(rules, row.period_type, start) + calendar.DAY
            row.updated_at = _now()
            return _schedule_view(row)
    except ReflectionConflict:
        return None


async def trigger_due_reviews(
    db: AsyncSession,
    *,
    today: date | None = None,
    now: datetime | None = None,
    limit: int = 20,
) -> list[ReviewScheduleRead]:
    """Generate at most one completed period per schedule, using the owner's calendar."""
    now = now or _now()
    # A coarse SQL bound includes all time zones. Scan in batches so a row that is
    # not yet due locally cannot starve other users behind it.
    upper = today or now.date() + calendar.DAY
    query = (
        select(PersonalReviewSchedule)
        .where(
            PersonalReviewSchedule.status == "active",
            PersonalReviewSchedule.period_start < upper,
        )
        .order_by(PersonalReviewSchedule.period_start, PersonalReviewSchedule.id)
        .limit(100)
    )
    cursor = None
    triggered = []
    while len(triggered) < limit:
        page = query
        if cursor is not None:
            start, identifier = cursor
            page = page.where(
                or_(
                    PersonalReviewSchedule.period_start > start,
                    and_(
                        PersonalReviewSchedule.period_start == start,
                        PersonalReviewSchedule.id > identifier,
                    ),
                )
            )
        rows = list(await db.scalars(page))
        if not rows:
            break
        cursor = (rows[-1].period_start, rows[-1].id)
        for row in rows:
            result = await _trigger_schedule(db, row, now, today)
            if result is not None:
                triggered.append(result)
                if len(triggered) == limit:
                    break
        if len(rows) < 100:
            break
    return triggered
