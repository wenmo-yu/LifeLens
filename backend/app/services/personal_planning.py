"""S3 领域服务：目标、决策、计划版本与全域共享资源账本。

周容量及本周手工行动仍是权威输入；本服务只读取它，不复制为第二套事实。
每个周窗口的资源版本由 personal_plan_ledgers 乐观锁保护，所有激活、
暂停、恢复和进度写入都必须在同一事务中重验并递增。
"""

from datetime import UTC, date, datetime
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.llm.provider import (
    DemoProvider,
    LLMProvider,
    ModelUnavailable,
    get_llm_provider,
    model_fallback,
)
from app.models.learning import LearningProgress
from app.models.personal_planning import (
    PersonalDecision,
    PersonalDecisionModelTask,
    PersonalGoal,
    PersonalGoalVersion,
    PersonalPlan,
    PersonalPlanLedger,
    PersonalPlanLog,
)
from app.runtime.store import check_write_scope
from app.schemas.personal_planning import (
    CareerActivation,
    CareerAdoption,
    DecisionCandidateRead,
    DecisionChoice,
    DecisionFollowupInput,
    DecisionInput,
    DecisionRead,
    GoalInput,
    GoalRead,
    GoalUpdate,
    PlanActionInput,
    PlanActionRead,
    PlanActivate,
    PlanDraftUpdate,
    PlanInput,
    PlanProgress,
    PlanProgressRead,
    PlanProgressUpdate,
    PlanRead,
    PlanRevisions,
    PlanStatusInput,
)
from app.services import personal_calendar as calendar
from app.services import personal_text_provenance as provenance
from app.services import personal_week as weeks

ACTIVE_GOAL_STATUSES = {"draft", "active"}
HISTORICAL_PLAN_STATUSES = {"paused", "cancelled", "superseded", "completed"}
DECISION_OUTBOUND_UNAVAILABLE = "当前仅支持离线演示候选。你仍可手动记录决定。"
PLAN_LOG_LIMIT = 500
# Scheduling constraints are mutable business facts (week capacity and the
# shared minute ledger). They are audited in the plan authority but are NOT
# immutable cognition inputs: activation and progress legitimately bump them.
PLAN_CONSTRAINT_KINDS = {"capacity", "ledger"}


class PlanConflict(ValueError):
    """输入版本、权限、资源占用或依赖校验失败。"""


def _now() -> datetime:
    return datetime.now(UTC)


def _authority_of(plan: PersonalPlan) -> dict:
    return plan.input_revision_set or {}


def _cognition_refs(evidence: list[dict] | None) -> list[dict]:
    """Refs that constitute knowledge authority, excluding mutable scheduling."""
    return [
        ref for ref in (evidence or [])
        if isinstance(ref, dict) and ref.get("kind") not in PLAN_CONSTRAINT_KINDS
    ]


def evidence_version(plan: PersonalPlan) -> str:
    """Stable version of the plan's cognition authority.

    Dependency edges bind to this, NOT to the plan's entity revision. Status
    changes (pause/resume/cancel) and actual-time logging advance the entity
    revision for optimistic concurrency, but must never invalidate or reroute
    the plan's evidence edges. Only a genuine content re-authorisation advances
    the evidence version. Legacy plans without the field use "1".
    """
    return str(_authority_of(plan).get("evidence_version") or "1")


async def inputs_current(db, plan: PersonalPlan) -> bool:
    """Whether every declared input of this plan's authority is still live.

    One rule for edit, activate and resume: a derived plan whose evidence was
    invalidated is never silently carried into a new version as if current.
    Edge lookup is scoped by the stable evidence_version, so ordinary status or
    progress writes (which bump the entity revision) cannot lose dependencies.
    """

    prior = _authority_of(plan)
    if prior.get("authority_status") == "needs_review":
        # K01/F5: a legacy authority that could not be uniquely classified is
        # explicitly quarantined even though evidence_version() still falls
        # back to "1" for legacy readers.
        return False
    if prior.get("provenance") == "manual_independent":
        return True
    evidence = _cognition_refs(prior.get("evidence_refs"))
    if not evidence:
        # A derived plan with no cognition inputs cannot be re-authorised by
        # merely carrying mutable capacity/ledger refs.
        return prior.get("provenance") != "derived"
    from sqlalchemy import select

    from app.models.personal_dependency import PersonalDependency

    ev_version = evidence_version(plan)
    for ref in evidence:
        # Evidence is the PARENT of this plan's dependency edge. Bind the child
        # to the stable evidence_version, never to the mutable entity revision.
        rows = (await db.scalars(
            select(PersonalDependency).where(
                PersonalDependency.owner_id == plan.user_id,
                PersonalDependency.parent_kind == ref["kind"],
                PersonalDependency.parent_id == str(ref["source_id"]),
                PersonalDependency.parent_version == str(ref.get("source_version") or "0"),
                PersonalDependency.child_kind == "plan",
                PersonalDependency.child_id == plan.id,
                PersonalDependency.child_version == ev_version,
            )
        )).all()
        if not rows or any(row.state != "active" for row in rows):
            return False
    return True


async def _carry_input_set(
    db, source: PersonalPlan, target: PersonalPlan, *, business: dict,
) -> None:
    """The single plan-version transition for authority and dependency edges.

    Copy the full authority of a plan revision and register matching edges on
    the new version ONLY when the source's inputs are still current. If they
    were invalidated, the new version keeps the references for review but is
    marked needs_review and carries NO fresh active edges, so it cannot be
    silently re-authorised by an edit. Provenance and Advice survive intact.
    """
    from app.services import personal_dependency as dependency

    prior = _authority_of(source)
    evidence = list(prior.get("evidence_refs") or [])
    carried = dict(business)
    for key in ("evidence_refs", "provenance", "advice"):
        if key in prior:
            carried[key] = prior[key]
    carried["evidence_refs"] = evidence
    current = await inputs_current(db, source)
    # A content edit keeps the SAME evidence version when the authority is
    # unchanged: status/progress edits must not create a new cognition grant.
    # Only when re-authorising from new evidence does the version advance.
    next_ev = evidence_version(source) if current else str(int(evidence_version(source)) + 1)
    carried["evidence_version"] = next_ev
    target.input_revision_set = carried
    target.review_state = "none" if current else "needs_review"
    if not current:
        return
    for ref in evidence:
        await dependency.register(
            db, target.user_id, ref["kind"], ref["source_id"],
            ref.get("source_version"), "plan", target.id, next_ev, "analysis_input",
        )


def _plan_action_view(actions: list[dict], logs: list[PersonalPlanLog]) -> list[PlanActionRead]:
    result = []
    for action in actions:
        entries = [item for item in logs if item.action_id == action["id"]]
        result.append(
            PlanActionRead(
                id=action["id"],
                title=action["title"],
                goal_ids=list(action.get("goal_ids") or []),
                planned_minutes=action["planned_minutes"],
                week_start=date.fromisoformat(action["week_start"]),
                depends_on=list(action.get("depends_on") or []),
                due_date=(
                    date.fromisoformat(action["due_date"]) if action.get("due_date") else None
                ),
                expected_outcome=str(action.get("expected_outcome") or ""),
                milestone_id=action.get("milestone_id"),
                origin=action.get("origin", "manual"),
                actual_minutes=sum(item.actual_minutes or 0 for item in entries),
                unknown_entries=sum(item.actual_minutes is None for item in entries),
                completed=any(item.completed for item in entries),
            )
        )
    return result


def _reserved(actions: list[PlanActionRead]) -> int:
    return sum(
        max(action.planned_minutes - action.actual_minutes, 0)
        for action in actions
        if not action.completed
    )


async def _ledger(db: AsyncSession, user_id: str, week: date) -> PersonalPlanLedger:
    row = await db.get(PersonalPlanLedger, (user_id, week))
    if row is None:
        row = PersonalPlanLedger(user_id=user_id, week_start=week, revision=0, updated_at=_now())
        db.add(row)
        await db.flush()
    return row


async def _bump_ledger(db: AsyncSession, user_id: str, ledger: PersonalPlanLedger) -> None:
    """Advance the ledger revision and retire edges bound to the old version (K22)."""
    from app.services import personal_dependency as dependency

    old = str(ledger.revision)
    ledger.revision += 1
    ledger.updated_at = _now()
    await dependency.invalidate_edge(
        db, user_id, "ledger", ledger.week_start.isoformat(), old,
        "本周时间安排已变化", propagate=True,
    )


async def _invalidate_old_version(
    db: AsyncSession, user_id: str, kind: str, identifier: str,
    old_revision: int, reason: str,
) -> None:
    """Retire dependency edges bound to the superseded entity revision (K22).

    Agent/plan manifests now record the REAL snapshot revision; without this
    the old edge would stay active and a changed goal/decision/career entry
    would silently keep its prior authorisation usable.
    """
    from app.services import personal_dependency as dependency

    await dependency.invalidate_edge(
        db, user_id, kind, identifier, str(old_revision), reason, propagate=True,
    )


async def _logs(db: AsyncSession, user_id: str, plan_ids: list[str]) -> list[PersonalPlanLog]:
    if not plan_ids:
        return []
    return list(
        await db.scalars(
            select(PersonalPlanLog)
            .where(
                PersonalPlanLog.user_id == user_id,
                PersonalPlanLog.plan_id.in_(plan_ids),
                PersonalPlanLog.withdrawn.is_(False),
            )
            .order_by(PersonalPlanLog.created_at, PersonalPlanLog.id)
        )
    )


async def _lineage_ids(db: AsyncSession, user_id: str, logical_key: str) -> list[str]:
    """同一逻辑计划的所有版本 ID；实际投入按稳定行动身份跨版本保留。"""
    rows = await db.scalars(
        select(PersonalPlan.id).where(
            PersonalPlan.user_id == user_id,
            PersonalPlan.logical_key == logical_key,
            PersonalPlan.deleted_at.is_(None),
        )
    )
    return list(rows)


def _action_logs(logs: list[PersonalPlanLog], action_id: str) -> list[PersonalPlanLog]:
    """匹配稳定行动身份；旧日志没有 action_id 时退回兼容旧 plan_id 的调用方。"""
    return [item for item in logs if item.action_id == action_id]


async def _lineage_logs(
    db: AsyncSession, user_id: str, logical_key: str
) -> list[PersonalPlanLog]:
    return await _logs(db, user_id, await _lineage_ids(db, user_id, logical_key))


async def _all_plan_logs_for_week(
    db: AsyncSession, user_id: str, week: date
) -> list[PersonalPlanLog]:
    """该用户该周的全部有效实际日志，仅以真实日志为事实来源，不依赖计划状态。

    日志归属由行动的稳定 ID 与其所属周决定，不随 plan_id 版本切换或计划暂停/
    取消而消失。行动 ID 相同但在其他周的日志不会混入。
    """
    plan_ids = select(PersonalPlan.id).where(
        PersonalPlan.user_id == user_id,
        PersonalPlan.week_start == week,
        PersonalPlan.deleted_at.is_(None),
    )
    window = await calendar.require_start(db, user_id, week)
    return list(
        await db.scalars(
            select(PersonalPlanLog)
            .where(
                PersonalPlanLog.user_id == user_id,
                PersonalPlanLog.plan_id.in_(plan_ids),
                PersonalPlanLog.withdrawn.is_(False),
                PersonalPlanLog.occurred_on >= week,
                PersonalPlanLog.occurred_on < window.week_end,
            )
            .order_by(PersonalPlanLog.created_at, PersonalPlanLog.id)
        )
    )


async def _goal_by_id(db: AsyncSession, user_id: str, goal_id: str) -> PersonalGoal | None:
    return await db.scalar(
        select(PersonalGoal).where(
            PersonalGoal.id == goal_id,
            PersonalGoal.user_id == user_id,
            PersonalGoal.deleted_at.is_(None),
        )
    )


async def _plan_view(db: AsyncSession, user_id: str, row: PersonalPlan) -> PlanRead:
    ledger = await db.get(PersonalPlanLedger, (user_id, row.week_start))
    week = await weeks.read_week(db, user_id, row.week_start)
    # B02：同一逻辑计划的所有版本日志按稳定行动身份展示，换版本不丢历史投入。
    logs = await _lineage_logs(db, user_id, row.logical_key)
    actions = _plan_action_view(row.actions, logs)
    # B01：实际投入来自全域真实日志，即使计划已暂停/取消也不退出账本；
    # 预留只统计仍 active 的计划，暂停/取消立即释放未执行部分。
    totals = await _week_totals(db, user_id, row.week_start)
    spent = totals["spent"]
    # 草稿未被激活，其假设占用只作展示、不进入已占用；已激活计划用全域统一口径。
    if row.status in {"active", "paused", "cancelled", "completed", "superseded"}:
        reserved = totals["reserved"]
    else:
        other_actions: list[PlanActionRead] = []
        for plan in totals["active"]:
            if plan.id == row.id:
                continue
            lineage = await _lineage_logs(db, user_id, plan.logical_key)
            other_actions.extend(
                action
                for action in _plan_action_view(plan.actions, lineage)
                if action.week_start == row.week_start
            )
        reserved = week.reserved_minutes + _reserved(other_actions)
        # 草稿列表的 available 是“若激活本草稿”的预估，而非全域已占用；
        # 全域权威余量由 week_ledger_summary 提供。
        own_actions = [action for action in actions if action.week_start == row.week_start]
        reserved += _reserved(own_actions)
    capacity = week.capacity_minutes
    available = capacity - spent - reserved if capacity is not None else None
    window = await calendar.require_start(db, user_id, row.week_start)
    current = await inputs_current(db, row)
    return PlanRead(
        id=row.id,
        logical_key=row.logical_key,
        week_start=row.week_start,
        week_end=week.week_end,
        time_zone=week.time_zone or window.time_zone,
        revision=row.revision,
        status=row.status,
        feasibility=row.feasibility,
        goal_ids=list(row.goal_ids),
        actions=actions,
        can_record_history=_can_record_history(row, logs),
        capacity_minutes=capacity,
        spent_minutes=spent,
        reserved_minutes=reserved,
        available_minutes=available,
        ledger_revision=ledger.revision if ledger else 0,
        capacity_revision=week.revision,
        input_revision_set=dict(row.input_revision_set),
        needs_replan=available is not None and available < 0,
        review_state="current" if current else "needs_review",
        created_at=row.created_at.astimezone(UTC),
    )


def _can_record_history(row: PersonalPlan, logs: list[PersonalPlanLog]) -> bool:
    return row.status in HISTORICAL_PLAN_STATUSES and (
        row.was_activated or any(log.plan_id == row.id for log in logs)
    )


async def ledger_revision(db: AsyncSession, user_id: str, week: date) -> int:
    row = await db.get(PersonalPlanLedger, (user_id, week))
    return row.revision if row else 0


async def _week_totals(db: AsyncSession, user_id: str, week: date) -> dict:
    """B01/B02 统一口径：实际投入按全域真实日志，预留只算 active 计划。

    - spent：周计划自身投入 + 该周所有计划的真实日志（含暂停/取消/历史版本），
      按稳定 action id 去重，不重复计时。
    - reserved：周计划自身预留 + 仅 active 计划中未完成行动的剩余预留。
    """
    view = await weeks.read_week(db, user_id, week)
    all_logs = await _all_plan_logs_for_week(db, user_id, week)
    active = list(
        await db.scalars(
            select(PersonalPlan).where(
                PersonalPlan.user_id == user_id,
                PersonalPlan.week_start == week,
                PersonalPlan.status == "active",
                PersonalPlan.deleted_at.is_(None),
            )
        )
    )
    reserved_actions: list[PlanActionRead] = []
    for plan in active:
        lineage = await _lineage_logs(db, user_id, plan.logical_key)
        reserved_actions.extend(
            action
            for action in _plan_action_view(plan.actions, lineage)
            if action.week_start == week
        )
    # 同一稳定行动 ID 若被多个 active 计划引用，预留不重复计算。
    by_action: dict[str, PlanActionRead] = {}
    for action in reserved_actions:
        by_action.setdefault(action.id, action)
    spent = view.spent_minutes + sum(item.actual_minutes or 0 for item in all_logs)
    reserved = view.reserved_minutes + _reserved(list(by_action.values()))
    return {"view": view, "active": active, "spent": spent, "reserved": reserved}


async def cross_entry_usage(db: AsyncSession, user_id: str, week: date) -> dict:
    """多目标计划在同一周窗口的资源占用，供普通周计划做统一准入。"""
    view = await weeks.read_week(db, user_id, week)
    all_logs = await _all_plan_logs_for_week(db, user_id, week)
    active = list(
        await db.scalars(
            select(PersonalPlan).where(
                PersonalPlan.user_id == user_id,
                PersonalPlan.week_start == week,
                PersonalPlan.status == "active",
                PersonalPlan.deleted_at.is_(None),
            )
        )
    )
    by_action: dict[str, PlanActionRead] = {}
    for plan in active:
        lineage = await _lineage_logs(db, user_id, plan.logical_key)
        for action in _plan_action_view(plan.actions, lineage):
            if action.week_start == week:
                by_action.setdefault(action.id, action)
    return {
        "spent": sum(item.actual_minutes or 0 for item in all_logs),
        "reserved": _reserved(list(by_action.values())),
        "plan_count": len(active),
        "capacity_revision": view.revision,
    }


async def week_ledger_summary(db: AsyncSession, user_id: str, week: date) -> dict:
    """按与激活校验相同的口径汇总周容量；周计划本身仍是权威输入。"""
    totals = await _week_totals(db, user_id, week)
    view = totals["view"]
    active = totals["active"]
    spent = totals["spent"]
    reserved = totals["reserved"]
    capacity = view.capacity_minutes
    available = capacity - spent - reserved if capacity is not None else None
    ledger = await db.get(PersonalPlanLedger, (user_id, week))
    return {
        "week_start": week,
        "week_end": view.week_end.isoformat(),
        "revision": ledger.revision if ledger else 0,
        "capacity_revision": view.revision,
        "capacity_minutes": capacity,
        **({"day_minutes": view.day_minutes} if view.day_minutes else {}),
        "reserved_minutes": reserved,
        "spent_minutes": spent,
        "available_minutes": available,
        "needs_replan": available is not None and available < 0,
        "plan_count": len(active),
    }


async def list_plans(
    db: AsyncSession, user_id: str, *, week: date | None = None, limit: int = 50
) -> list[PlanRead]:
    query = select(PersonalPlan).where(
        PersonalPlan.user_id == user_id, PersonalPlan.deleted_at.is_(None)
    )
    if week is not None:
        query = query.where(PersonalPlan.week_start == week)
    rows = list(
        await db.scalars(
            query.order_by(PersonalPlan.created_at.desc(), PersonalPlan.id.desc()).limit(limit)
        )
    )
    return [await _plan_view(db, user_id, row) for row in rows]


async def read_plan(db: AsyncSession, user_id: str, plan_id: str) -> PlanRead:
    row = await db.get(PersonalPlan, plan_id)
    if row is None or row.user_id != user_id or row.deleted_at is not None:
        raise LookupError("找不到该计划版本")
    return await _plan_view(db, user_id, row)


def _validate_dependencies(actions: list[dict]) -> list[str]:
    ids = [action["id"] for action in actions]
    known = set(ids)
    conflicts = []
    for action in actions:
        for dependency in action.get("depends_on") or []:
            if dependency not in known:
                conflicts.append(f"行动 {action['title']} 的前置行动不在本计划中")
    edges = {action["id"]: list(action.get("depends_on") or []) for action in actions}
    visiting: set[str] = set()
    visited: set[str] = set()

    def has_cycle(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        for parent in edges.get(node, []):
            if parent in known and has_cycle(parent):
                return True
        visiting.remove(node)
        visited.add(node)
        return False

    if any(has_cycle(action_id) for action_id in ids):
        conflicts.append("行动依赖存在环，请修改后再校验")
    return conflicts


async def _validate(
    db: AsyncSession,
    user_id: str,
    week: date,
    actions: list[dict],
    goal_ids: list[str],
    revisions: PlanRevisions,
    replaces: list[str],
    *,
    exclude_id: str | None = None,
    replacing_lineage: str | None = None,
) -> tuple[str, list[str], int | None]:
    conflicts: list[str] = []
    current = await weeks.read_week(db, user_id, week)
    if current.capacity_minutes is None:
        return "needs_input", ["请先保存该周可用时间和目标"], None
    if current.revision != revisions.capacity_revision:
        raise PlanConflict("本周计划已更新，请重新读取容量后再提交")
    ledger = await _ledger(db, user_id, week)
    if ledger.revision != revisions.ledger_revision:
        raise PlanConflict("本周时间安排已变化，请重新读取还可安排的时间后再提交")

    referenced = [*goal_ids]
    for item in actions:
        referenced.extend(item.get("goal_ids") or [])
    # B311/Z18：待复核目标在新增/重排/激活时统一拦截，但只影响能否排期，
    # 不删除既有实际投入与历史计划。暂停/取消仍由状态机单独放行。
    from app.services import personal_source_review as source_review

    pending_goals = (await source_review.pending_ids(db, user_id)).get("goal", set())
    deadlines: dict[str, date | None] = {}
    milestones: dict[str, dict[str, dict]] = {}
    for goal_id in dict.fromkeys(referenced):
        goal = await _goal_by_id(db, user_id, goal_id)
        if goal is None or goal.status not in ACTIVE_GOAL_STATUSES:
            conflicts.append(f"目标 {goal_id} 不存在或不可用于排期")
            continue
        if revisions.goal_revisions.get(goal_id) != goal.revision:
            conflicts.append(f"目标 {goal_id} 已更新，请重新读取后再提交")
        if goal_id in pending_goals:
            conflicts.append(f"目标 {goal_id} 的来源待复核，请核对后再排期")
        target = goal.target_date
        # B310/Z17：目标已过期限必须重新确认或给出明确补救计划；期限落在本周内
        # 的行动必须给出明确完成日，不能只靠“本周”含糊通过。
        if target is not None and target < week:
            conflicts.append(f"目标 {goal_id} 的截止日期早于本周，请重新确认期限或补救计划")
        deadlines[goal_id] = target
        milestones[goal_id] = {entry["id"]: entry for entry in goal.milestones or []}

    conflicts.extend(_validate_dependencies(actions))
    by_id = {action["id"]: action for action in actions}
    for action in actions:
        if action.get("source_withdrawn"):
            conflicts.append("请重新核对来源已撤回的行动")
        field_week = action.get("week_start") or week.isoformat()
        if date.fromisoformat(field_week) != week:
            conflicts.append(f"行动 {action['title']} 属于其他周窗口")
        due = date.fromisoformat(action["due_date"]) if action.get("due_date") else None
        if due and due < week:
            conflicts.append(f"行动 {action['title']} 的截止日期早于本周")
        if due and due >= current.week_end:
            conflicts.append(f"行动 {action['title']} 的截止日期超出本周")
        # S05/Q10/B310：有明确目标截止时，行动截止不得越过目标截止；期限落在
        # 本周内时行动必须给出明确完成日，否则视为信息不完整（needs_input），
        # 不能靠“本周”含糊通过。
        for goal_id in action.get("goal_ids") or []:
            target = deadlines.get(goal_id)
            if target is not None and target < current.week_end and due is None:
                conflicts.append(
                    f"行动 {action['title']} 缺少完成日期，目标 {goal_id} 有本周内期限"
                )
            if due and target and due > target:
                conflicts.append(f"行动 {action['title']} 晚于目标 {goal_id} 的截止日期")
        milestone_id = action.get("milestone_id")
        if milestone_id:
            linked = [milestones.get(goal_id, {}).get(milestone_id)
                      for goal_id in action.get("goal_ids") or []]
            if not any(linked):
                conflicts.append(f"行动 {action['title']} 的里程碑不属于关联目标")
        for predecessor in action.get("depends_on") or []:
            prior = by_id.get(predecessor)
            if prior is None:
                continue
            prior_due = (
                date.fromisoformat(prior["due_date"]) if prior.get("due_date") else None
            )
            if due and prior_due and prior_due > due:
                conflicts.append(f"行动 {action['title']} 的依赖截止晚于本行动")

    totals = await _week_totals(db, user_id, week)
    active = [plan for plan in totals["active"] if plan.id != exclude_id]
    # B04：replaces 明确按稳定 action id 排除，不再以 plan_id 混用。
    replaced = set(replaces)
    if replaced - {
        action["id"] for plan in active if plan.logical_key == replacing_lineage
        for action in plan.actions
    }:
        raise PlanConflict("只能替换同一计划的活动行动")
    other_actions: list[PlanActionRead] = []
    for plan in active:
        lineage = await _lineage_logs(db, user_id, plan.logical_key)
        other_actions.extend(
            action
            for action in _plan_action_view(plan.actions, lineage)
            if action.week_start == week
            and (plan.logical_key != replacing_lineage or action.id not in replaced)
        )
    by_action: dict[str, PlanActionRead] = {}
    for action in other_actions:
        by_action.setdefault(action.id, action)
    # 候选行动的剩余预留要扣除该稳定行动已有的真实投入（包含本计划历史版本），
    # 否则恢复/重排会把已完成的投入重复计入预留。
    candidate = [
        action
        for action in _plan_action_view(actions, await _all_plan_logs_for_week(db, user_id, week))
        if action.week_start == week
    ]
    # 实际投入已经是全域事实，不因替换而退出；候选只增加剩余预留。
    for action in candidate:
        if action.id in by_action:
            conflicts.append(f"行动 {action.title} 已在另一个活动计划中")
    used = (
        totals["spent"]
        + current.reserved_minutes
        + _reserved(list(by_action.values()))
        + _reserved(candidate)
    )
    if used > current.capacity_minutes:
        conflicts.append(
            f"本周共需 {used} 分钟，超过容量 {current.capacity_minutes} 分钟"
        )
    return ("infeasible" if conflicts else "feasible"), conflicts, current.capacity_minutes


async def _normalize_actions(
    actions, week: date, goal_ids: list[str], request_key: str | None = None
) -> list[dict]:
    """规范化行动；无客户端 ID 时按请求键与序号稳定生成，保证重试幂等。"""
    result = []
    seen: set[str] = set()
    for index, item in enumerate(actions):
        if item.id:
            action_id = str(item.id)
        elif request_key:
            action_id = str(uuid5(NAMESPACE_URL, f"lifelens:plan:{request_key}:{index}"))
        else:
            action_id = str(uuid4())
        if action_id in seen:
            raise PlanConflict("行动 ID 重复")
        seen.add(action_id)
        if not set(item.goal_ids) <= set(goal_ids):
            raise PlanConflict("行动关联的目标不在计划目标列表中")
        result.append(
            {
                "id": action_id,
                "title": item.title,
                "goal_ids": list(item.goal_ids),
                "planned_minutes": item.planned_minutes,
                "week_start": (item.week_start or week).isoformat(),
                "depends_on": list(item.depends_on),
                "due_date": item.due_date.isoformat() if item.due_date else None,
                "expected_outcome": item.expected_outcome,
                **({"milestone_id": str(item.milestone_id)} if item.milestone_id else {}),
                "origin": item.origin,
            }
        )
    return result


async def create_goal(db: AsyncSession, user_id: str, data: GoalInput) -> GoalRead:
    await check_write_scope(db, user_id)
    existing = await db.scalar(
        select(PersonalGoal).where(
            PersonalGoal.user_id == user_id, PersonalGoal.request_key == str(data.request_key)
        )
    )
    if existing is not None:
        if (
            existing.deleted_at is not None
            or existing.title != data.title
            or existing.domain != data.domain
            or existing.priority != data.priority
            or existing.success_criteria != data.success_criteria
            or existing.target_date != data.target_date
            or existing.status != data.status
        ):
            raise PlanConflict("本次保存请求已用于其他目标")
        return _goal_view(existing)
    goal = PersonalGoal(
        id=str(uuid4()),
        user_id=user_id,
        request_key=str(data.request_key),
        title=data.title,
        domain=data.domain,
        priority=data.priority,
        success_criteria=data.success_criteria,
        target_date=data.target_date,
        status=data.status,
        revision=1,
        created_at=_now(),
    )
    db.add(goal)
    _save_goal_version(db, goal, goal.created_at)
    await db.flush()
    return _goal_view(goal)


def _goal_view(goal: PersonalGoal) -> GoalRead:
    return GoalRead(
        id=goal.id,
        revision=goal.revision,
        title=goal.title,
        domain=goal.domain,
        priority=goal.priority,
        success_criteria=goal.success_criteria,
        target_date=goal.target_date,
        milestones=goal.milestones or [],
        status=goal.status,
        created_at=(
            goal.created_at.replace(tzinfo=UTC)
            if goal.created_at.tzinfo is None else goal.created_at.astimezone(UTC)
        ),
    )


def _save_goal_version(db: AsyncSession, goal: PersonalGoal, known_at: datetime) -> None:
    snapshot = _goal_view(goal).model_dump(mode="json")
    if goal.field_provenance:
        snapshot["field_provenance"] = goal.field_provenance
    db.add(PersonalGoalVersion(
        goal_id=goal.id, revision=goal.revision, user_id=goal.user_id, known_at=known_at,
        snapshot=snapshot,
    ))


def _goal_value_map(goal: PersonalGoal) -> dict[str, object]:
    values: dict[str, object] = {
        "title": goal.title or "",
        "success_criteria": goal.success_criteria or "",
    }
    for item in goal.milestones or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        identifier = str(item["id"])
        for field in ("stage", "title", "expected_outcome"):
            values[f"milestones.{identifier}.{field}"] = item.get(field) or ""
    return values


def _goal_redact_path(goal: PersonalGoal, path: str) -> bool:
    if path == "title":
        goal.title = provenance.REDACTED_TEXT
        return True
    if path == "success_criteria":
        goal.success_criteria = provenance.REDACTED_TEXT
        return True
    parts = path.split(".")
    if len(parts) == 3 and parts[0] == "milestones" and parts[2] in {
        "stage", "title", "expected_outcome",
    }:
        entries = [
            dict(item) if isinstance(item, dict) else item
            for item in (goal.milestones or [])
        ]
        hit = False
        for item in entries:
            if isinstance(item, dict) and str(item.get("id")) == parts[1]:
                item[parts[2]] = provenance.REDACTED_TEXT
                hit = True
        if hit:
            goal.milestones = entries
        return hit
    return False


def _decision_value_map(row: PersonalDecision) -> dict[str, object]:
    return {
        "question": row.question or "",
        "assumptions": row.assumptions or "",
        "rationale": row.rationale or "",
    }


def _decision_redact_path(row: PersonalDecision, path: str) -> bool:
    if path in {"question", "assumptions", "rationale"}:
        setattr(row, path, provenance.REDACTED_TEXT)
        return True
    return False


def _plan_value_map(row: PersonalPlan) -> dict[str, object]:
    values: dict[str, object] = {}
    for action in row.actions or []:
        if not isinstance(action, dict):
            continue
        identifier = str(action.get("id"))
        values[f"actions.{identifier}.title"] = action.get("title") or ""
        values[f"actions.{identifier}.expected_outcome"] = action.get("expected_outcome") or ""
    return values


def _plan_redact_path(row: PersonalPlan, path: str) -> bool:
    parts = path.split(".")
    if len(parts) != 3 or parts[0] != "actions" or parts[2] not in {
        "title", "expected_outcome",
    }:
        return False
    entries = [
        dict(item) if isinstance(item, dict) else item for item in (row.actions or [])
    ]
    hit = False
    for item in entries:
        if isinstance(item, dict) and str(item.get("id")) == parts[1]:
            item[parts[2]] = provenance.REDACTED_TEXT
            hit = True
    if hit:
        row.actions = entries
        row.feasibility = "needs_input"
    return hit


def _drop_provenance_prefixes(row, prefixes: set[str]) -> None:
    document = getattr(row, "field_provenance", None)
    if not isinstance(document, dict) or document.get("contract") != provenance.CONTRACT:
        return
    fields = {
        path: entry
        for path, entry in (document.get("fields") or {}).items()
        if not any(path == prefix or path.startswith(prefix + ".") for prefix in prefixes)
    }
    if fields != (document.get("fields") or {}):
        row.field_provenance = {**document, "fields": fields}


async def set_generated_fields(
    db: AsyncSession, owner: str, kind: str, target_id: str, fields: dict[str, dict],
) -> int:
    """Record which source nodes a generated text field was derived from (K12)."""
    models = {"goal": PersonalGoal, "decision": PersonalDecision, "plan": PersonalPlan}
    model = models.get(kind)
    if model is None:
        raise ValueError("不支持的目标类型")
    row = await db.get(model, target_id)
    if row is None or row.user_id != owner:
        return 0
    prior = row.field_provenance if isinstance(row.field_provenance, dict) else None
    document = provenance.merge_fields(prior, fields)
    row.field_provenance = document
    if kind == "goal":
        version = await db.scalar(
            select(PersonalGoalVersion).where(
                PersonalGoalVersion.user_id == owner,
                PersonalGoalVersion.goal_id == row.id,
                PersonalGoalVersion.revision == row.revision,
            )
        )
        if version is not None:
            version.snapshot = {**(version.snapshot or {}), "field_provenance": document}
    await db.flush()
    return len(document.get("fields") or {})


async def erase_generated_text(
    db: AsyncSession, owner: str, grouped: dict[str, list[str] | set[str]],
) -> dict:
    """K12: clear generated text fields whose source nodes are being erased.

    Only fields with an explicit provenance match are redacted; independent
    text, business skeleton values and legacy rows (no provenance) stay. Every
    stored goal snapshot is treated the same way so history cannot keep a copy.
    """
    normalized = {
        str(kind): {str(item) for item in ids or ()}
        for kind, ids in (grouped or {}).items()
        if ids
    }
    summary = {"fields_redacted": 0, "goals": 0, "decisions": 0, "plans": 0}
    if not normalized:
        return summary

    goals = list(await db.scalars(
        select(PersonalGoal).where(PersonalGoal.user_id == owner)
    ))
    for goal in goals:
        document, paths = provenance.redact_matching(goal.field_provenance, normalized)
        if not paths:
            continue
        changed = [path for path in paths if _goal_redact_path(goal, path)]
        if changed:
            goal.field_provenance = document
            summary["goals"] += 1
            summary["fields_redacted"] += len(changed)
    # Historical snapshots are scanned for the whole owner: a later user edit
    # drops current provenance but the older generated version still holds a copy.
    versions = list(await db.scalars(
        select(PersonalGoalVersion).where(PersonalGoalVersion.user_id == owner)
    ))
    for version in versions:
        snapshot = dict(version.snapshot or {})
        document, paths = provenance.redact_matching(
            snapshot.get("field_provenance"), normalized,
        )
        if not paths:
            continue
        changed = []
        for path in paths:
            if path == "title":
                snapshot["title"] = provenance.REDACTED_TEXT
                changed.append(path)
            elif path == "success_criteria":
                snapshot["success_criteria"] = provenance.REDACTED_TEXT
                changed.append(path)
            elif path.startswith("milestones."):
                parts = path.split(".")
                if len(parts) != 3 or parts[2] not in {
                    "stage", "title", "expected_outcome",
                }:
                    continue
                items = [
                    dict(item) if isinstance(item, dict) else item
                    for item in (snapshot.get("milestones") or [])
                ]
                hit = False
                for item in items:
                    if isinstance(item, dict) and str(item.get("id")) == parts[1]:
                        item[parts[2]] = provenance.REDACTED_TEXT
                        hit = True
                if hit:
                    snapshot["milestones"] = items
                    changed.append(path)
        if changed:
            snapshot["field_provenance"] = document
            version.snapshot = snapshot
            summary["fields_redacted"] += len(changed)

    decisions = list(await db.scalars(
        select(PersonalDecision).where(PersonalDecision.user_id == owner)
    ))
    for decision in decisions:
        document, paths = provenance.redact_matching(decision.field_provenance, normalized)
        if not paths:
            continue
        changed = [path for path in paths if _decision_redact_path(decision, path)]
        if changed:
            decision.field_provenance = document
            summary["decisions"] += 1
            summary["fields_redacted"] += len(changed)

    plans = list(await db.scalars(
        select(PersonalPlan).where(PersonalPlan.user_id == owner)
    ))
    for plan in plans:
        document, paths = provenance.redact_matching(plan.field_provenance, normalized)
        if not paths:
            continue
        changed = [path for path in paths if _plan_redact_path(plan, path)]
        if changed:
            plan.field_provenance = document
            summary["plans"] += 1
            summary["fields_redacted"] += len(changed)
    await db.flush()
    return summary


async def goals_before(
    db: AsyncSession, user_id: str, cutoff: datetime,
) -> tuple[list[dict], int]:
    # The left join keeps migrated goals with no known state at the historical cutoff.
    version = PersonalGoalVersion
    latest = (
        select(version.goal_id, func.max(version.revision).label("revision"))
        .where(version.user_id == user_id, version.known_at < cutoff)
        .group_by(version.goal_id)
        .subquery()
    )
    rows = await db.execute(
        select(version.snapshot, version.known_at).select_from(PersonalGoal)
        .outerjoin(latest, latest.c.goal_id == PersonalGoal.id)
        .outerjoin(version, (version.goal_id == latest.c.goal_id)
                   & (version.revision == latest.c.revision))
        .where(PersonalGoal.user_id == user_id, PersonalGoal.deleted_at.is_(None),
               PersonalGoal.created_at < cutoff)
        .order_by(PersonalGoal.id)
    )
    known = []
    unknown = 0
    for snapshot, known_at in rows:
        if snapshot is None:
            unknown += 1
        else:
            known.append({
                **snapshot, "known_at": known_at.replace(tzinfo=UTC).isoformat()
                if known_at.tzinfo is None else known_at.astimezone(UTC).isoformat(),
            })
    return known, unknown


async def list_goals(db: AsyncSession, user_id: str) -> list[GoalRead]:
    rows = await db.scalars(
        select(PersonalGoal).where(
            PersonalGoal.user_id == user_id, PersonalGoal.deleted_at.is_(None)
        ).order_by(PersonalGoal.priority, PersonalGoal.created_at, PersonalGoal.id)
    )
    return [_goal_view(row) for row in rows]


async def read_goal(db: AsyncSession, user_id: str, goal_id: str) -> GoalRead:
    goal = await _goal_by_id(db, user_id, goal_id)
    if goal is None:
        raise LookupError("找不到该目标")
    return _goal_view(goal)


async def update_goal(db: AsyncSession, user_id: str, goal_id: str, data: GoalUpdate) -> GoalRead:
    await check_write_scope(db, user_id)
    goal = await _goal_by_id(db, user_id, goal_id)
    if goal is None:
        raise LookupError("找不到该目标")
    if goal.revision != data.revision:
        raise PlanConflict("目标已更新，请重新读取后再提交")
    changes = data.model_dump(exclude={"revision"}, exclude_unset=True)
    if any(value is None for field, value in changes.items() if field != "target_date"):
        raise PlanConflict("目标字段不能为空")
    entries = data.milestones
    if entries is not None and len({item.id for item in entries}) != len(entries):
        raise PlanConflict("里程碑身份不能重复")
    if entries is not None:
        changes["milestones"] = data.model_dump(mode="json")["milestones"]
    milestones = changes.get("milestones", goal.milestones or [])
    target = changes.get("target_date", goal.target_date)
    if target and any(
        item.get("due_date") and date.fromisoformat(item["due_date"]) > target
        for item in milestones
    ):
        raise PlanConflict("里程碑期限不能晚于目标期限")
    for field, value in changes.items():
        setattr(goal, field, value)
    _drop_provenance_prefixes(goal, set(changes) & {"title", "success_criteria", "milestones"})
    if changes:
        old_revision = goal.revision
        goal.revision += 1
        _save_goal_version(db, goal, _now())
        await _reconcile_goal_plans(db, user_id, goal, forget=False)
        await _invalidate_old_version(
            db, user_id, "goal", goal.id, old_revision, "目标已更新",
        )
    await db.flush()
    return _goal_view(goal)


async def forget_goal(db: AsyncSession, user_id: str, goal_id: str, revision: int) -> None:
    from app.services.personal_model import forget_recoverable_source

    await check_write_scope(db, user_id)
    goal = await _goal_by_id(db, user_id, goal_id)
    if goal is None:
        raise LookupError("找不到该目标")
    if goal.revision != revision:
        raise PlanConflict("目标已更新，请重新读取后再提交")
    goal.deleted_at = _now()
    await forget_recoverable_source(db, user_id, "goal_ids", goal_id)
    await db.execute(delete(PersonalGoalVersion).where(
        PersonalGoalVersion.user_id == user_id, PersonalGoalVersion.goal_id == goal.id,
    ))
    await _reconcile_goal_plans(db, user_id, goal, forget=True)
    from app.services.personal_reflection import withdraw_projections

    await withdraw_projections(db, user_id, {goal_id})
    goal.title = ""
    goal.domain = ""
    goal.success_criteria = ""
    goal.target_date = None
    goal.milestones = None
    goal.field_provenance = None
    await db.flush()


async def _reconcile_goal_plans(
    db: AsyncSession, user_id: str, goal: PersonalGoal, *, forget: bool,
) -> None:
    plans = await db.scalars(select(PersonalPlan).where(
        PersonalPlan.user_id == user_id,
        PersonalPlan.deleted_at.is_(None),
    ))
    changed_weeks: set[date] = set()
    for plan in plans:
        if goal.id not in plan.goal_ids and all(
            goal.id not in action.get("goal_ids", []) for action in plan.actions
        ):
            continue
        current = plan.status in {"active", "paused", "draft"}
        if current:
            plan.feasibility = "needs_input"
            changed_weeks.add(plan.week_start)
        if not forget and (not current or goal.status in ACTIVE_GOAL_STATUSES):
            continue
        actions = []
        removed = set()
        for action in plan.actions:
            linked = action.get("goal_ids") or []
            remaining = [goal_id for goal_id in linked if goal_id != goal.id]
            if current and goal.id in linked and not remaining:
                removed.add(action["id"])
            else:
                updated = {**action, "goal_ids": remaining}
                if any(item["id"] == action.get("milestone_id") for item in goal.milestones or []):
                    updated["milestone_id"] = None
                actions.append(updated)
        plan.goal_ids = [goal_id for goal_id in plan.goal_ids if goal_id != goal.id]
        plan.actions = actions
        if current and (not actions or any(
            removed.intersection(action.get("depends_on") or []) for action in actions
        )):
            plan.status = "cancelled" if not actions else "paused"
        if forget:
            revisions = dict(plan.input_revision_set)
            revisions["goal_revisions"] = {
                key: value for key, value in revisions.get("goal_revisions", {}).items()
                if key != goal.id
            }
            plan.input_revision_set = revisions
    for week in changed_weeks:
        ledger = await _ledger(db, user_id, week)
        await _bump_ledger(db, user_id, ledger)


async def withdraw_model_plan(
    db: AsyncSession, owner: str, adopted_id: str, original_id: str | None,
) -> None:
    """Clear source-derived action text throughout the lineage while preserving actuals."""
    adopted = await db.get(PersonalPlan, adopted_id)
    if adopted is None or adopted.user_id != owner:
        return
    original = await db.get(PersonalPlan, original_id) if original_id is not None else None
    original_ids = {
        item["id"] for item in original.actions
    } if original is not None and original.user_id == owner else set()
    derived_ids = {item["id"] for item in adopted.actions} - original_ids
    if not derived_ids:
        return
    plans = await db.scalars(select(PersonalPlan).where(
        PersonalPlan.user_id == owner, PersonalPlan.logical_key == adopted.logical_key,
        PersonalPlan.revision >= adopted.revision,
    ))
    changed = set()
    for row in plans:
        if derived_ids.isdisjoint(item["id"] for item in row.actions):
            continue
        row.actions = [
            {**item, "title": "来源已撤回，请重新确认行动", "expected_outcome": "",
             "source_withdrawn": True}
            if item["id"] in derived_ids else item for item in row.actions
        ]
        row.feasibility = "needs_input"
        changed.add(row.id)
    ledger = await _ledger(db, owner, adopted.week_start)
    await _bump_ledger(db, owner, ledger)
    from app.services.personal_reflection import withdraw_projections

    await withdraw_projections(db, owner, changed)


async def create_decision(db: AsyncSession, user_id: str, data: DecisionInput) -> DecisionRead:
    await check_write_scope(db, user_id)
    existing = await db.scalar(
        select(PersonalDecision).where(
            PersonalDecision.user_id == user_id,
            PersonalDecision.request_key == str(data.request_key),
        )
    )
    if existing is not None:
        if (
            existing.deleted_at is not None
            or existing.question != data.question
            or existing.options != data.options
        ):
            raise PlanConflict("本次保存请求已用于其他决策")
        return _decision_view(existing)
    decision = PersonalDecision(
        id=str(uuid4()),
        user_id=user_id,
        request_key=str(data.request_key),
        question=data.question,
        options=list(data.options),
        criteria=list(data.criteria),
        assumptions=data.assumptions,
        revision=1,
        created_at=_now(),
    )
    db.add(decision)
    await db.flush()
    return _decision_view(decision)


def _decision_view(row: PersonalDecision) -> DecisionRead:
    return DecisionRead(
        id=row.id,
        revision=row.revision,
        question=row.question,
        options=list(row.options),
        criteria=list(row.criteria),
        assumptions=row.assumptions,
        selected_option=row.selected_option,
        rationale=row.rationale,
        decided_at=row.decided_at.astimezone(UTC) if row.decided_at else None,
        followups=row.followups or [],
        created_at=row.created_at.astimezone(UTC),
    )


async def list_decisions(db: AsyncSession, user_id: str) -> list[DecisionRead]:
    rows = await db.scalars(
        select(PersonalDecision).where(
            PersonalDecision.user_id == user_id, PersonalDecision.deleted_at.is_(None)
        ).order_by(PersonalDecision.created_at.desc(), PersonalDecision.id.desc())
    )
    return [_decision_view(row) for row in rows]


async def decide(
    db: AsyncSession, user_id: str, decision_id: str, data: DecisionChoice,
) -> DecisionRead:
    await check_write_scope(db, user_id)
    row = await db.scalar(
        select(PersonalDecision).where(
            PersonalDecision.id == decision_id,
            PersonalDecision.user_id == user_id,
            PersonalDecision.deleted_at.is_(None),
        )
    )
    if row is None:
        raise LookupError("找不到该决策")
    if row.revision != data.revision:
        raise PlanConflict("决策已更新，请重新读取后再提交")
    if data.selected_option not in row.options:
        raise PlanConflict("所选路径不在决策候选项中")
    old_revision = row.revision
    row.selected_option = data.selected_option
    row.rationale = data.rationale
    _drop_provenance_prefixes(row, {"rationale"})
    row.decided_at = _now()
    row.revision += 1
    await _invalidate_old_version(
        db, user_id, "decision", row.id, old_revision, "决策已更新",
    )
    await db.flush()
    return _decision_view(row)


async def add_decision_followup(
    db: AsyncSession, user_id: str, decision_id: str, data: DecisionFollowupInput,
) -> DecisionRead:
    await check_write_scope(db, user_id)
    row = await db.get(PersonalDecision, decision_id, populate_existing=True)
    if row is None or row.user_id != user_id or row.deleted_at is not None:
        raise LookupError("找不到该决策")
    followups = row.followups or []
    fields = data.model_dump(mode="json", exclude={"revision"})
    fields["outcome"] = data.outcome.strip()
    fields["learning"] = data.learning.strip()
    previous = next(
        (item for item in followups if item["request_key"] == fields["request_key"]), None,
    )
    if previous:
        if any(previous[key] != value for key, value in fields.items()):
            raise PlanConflict("本次提交已用于另一条决策回访")
        return _decision_view(row)
    if row.revision != data.revision or row.selected_option is None or row.decided_at is None:
        raise PlanConflict("请从最新版本的已决定事项记录结果")
    if not fields["outcome"]:
        raise ValueError("请填写已经观察到的结果")
    rules = await calendar.load(db, user_id)
    decided_at = row.decided_at if row.decided_at.tzinfo else row.decided_at.replace(tzinfo=UTC)
    if not rules.today(decided_at) <= data.observed_on <= rules.today(_now()):
        raise ValueError("结果日期须在决定日与今天之间")
    if len(followups) >= 30:
        raise PlanConflict("此决策已保存 30 条回访")
    old_revision = row.revision
    row.followups = [*followups, {**fields, "choice": row.selected_option}]
    row.revision += 1
    await _invalidate_old_version(
        db, user_id, "decision", row.id, old_revision, "决策回访已更新",
    )
    await db.flush()
    return _decision_view(row)


async def forget_decision(db: AsyncSession, user_id: str, decision_id: str, revision: int) -> None:
    from app.services.personal_model import forget_recoverable_source
    from app.services.personal_reflection import withdraw_projections

    await check_write_scope(db, user_id)
    decision = await db.get(PersonalDecision, decision_id)
    if decision is None or decision.user_id != user_id or decision.deleted_at is not None:
        raise LookupError("找不到该决策")
    if decision.revision != revision:
        raise PlanConflict("决策已更新，请重新读取后再提交")
    await withdraw_projections(db, user_id, {decision_id})
    await forget_recoverable_source(db, user_id, "decision_ids", decision_id)
    # F405：决策分析使用单数 decision_id，必须同样撤回。
    await forget_recoverable_source(db, user_id, "decision_id", decision_id)
    await db.execute(delete(PersonalDecisionModelTask).where(
        PersonalDecisionModelTask.user_id == user_id,
        PersonalDecisionModelTask.decision_id == decision_id,
    ))
    decision.deleted_at = _now()
    decision.question = ""
    decision.options = []
    decision.criteria = []
    decision.assumptions = ""
    decision.selected_option = None
    decision.rationale = ""
    decision.decided_at = None
    decision.followups = None
    decision.field_provenance = None


async def decision_candidate(
    db: AsyncSession,
    user_id: str,
    decision_id: str,
    provider: LLMProvider | None = None,
) -> DecisionCandidateRead:
    """Return one reviewable proposal without writing it as the user's decision."""

    row = await db.scalar(
        select(PersonalDecision).where(
            PersonalDecision.id == decision_id,
            PersonalDecision.user_id == user_id,
            PersonalDecision.deleted_at.is_(None),
        )
    )
    if row is None:
        raise LookupError("找不到该决策")
    if row.selected_option is not None:
        raise PlanConflict("该决策已确认；请新建决策后再生成候选")

    if not decision_demo_available():
        raise PlanConflict(DECISION_OUTBOUND_UNAVAILABLE)
    selected_provider = provider or get_llm_provider("analysis")
    if not isinstance(selected_provider, DemoProvider):
        raise PlanConflict(DECISION_OUTBOUND_UNAVAILABLE)
    schema = {
        "type": "object",
        "properties": {
            "selected_option": {"type": "string", "enum": list(row.options)},
            "rationale": {"type": "string", "minLength": 1, "maxLength": 2000},
        },
        "required": ["selected_option", "rationale"],
        "additionalProperties": False,
    }
    prompt = "\n".join([
        f"问题：{row.question}",
        "候选项：" + "、".join(row.options),
        "判断标准：" + ("、".join(row.criteria) if row.criteria else "未指定"),
        f"已知条件：{row.assumptions or '未指定'}",
        "只提出建议，不要声称已经替用户作出决定。",
    ])
    fallback: dict[str, object] = {}
    try:
        value = await selected_provider.generate_json(
            system_prompt=(
                "你是个人决策助手。依据给出的候选项与标准提出一项建议，"
                "并说明简短理由。不要保存、确认或替用户作出决定。"
            ),
            user_prompt=prompt,
            schema=schema,
            operation="personal.decision_candidate",
        )
        selected = value.get("selected_option")
        rationale = value.get("rationale")
        if selected not in row.options:
            raise ValueError("模型候选不在用户给出的选项中")
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError("模型候选缺少理由")
        rationale = rationale.strip()[:2000]
    except ModelUnavailable as exc:
        raise PlanConflict(str(exc)) from exc
    except (RuntimeError, ValueError, KeyError, TypeError) as exc:
        fallback = model_fallback(
            selected_provider, exc, "personal.decision_candidate",
        )
        # B35：不得把列表第一项包装成可靠推荐；无可靠候选时不给出选择。
        selected = None
        rationale = "模型没有给出可用候选；请自行比较选项，本建议不会自动保存。"
    diagnostics = selected_provider.diagnostics
    return DecisionCandidateRead(
        decision_id=row.id,
        revision=row.revision,
        question=row.question,
        options=list(row.options),
        criteria=list(row.criteria),
        selected_option=selected,
        rationale=rationale,
        provider=str(fallback.get("provider") or diagnostics.get("provider", "unknown")),
        model=str(fallback.get("model") or diagnostics.get("model", "unknown")),
        fallback=bool(fallback.get("fallback", False)),
        fallback_reason=(
            str(fallback["fallback_reason"]) if fallback.get("fallback_reason") else None
        ),
    )


def decision_demo_available() -> bool:
    return get_settings().ai_provider.strip().lower() == "demo"


async def save_draft(db: AsyncSession, user_id: str, data: PlanInput) -> PlanRead:
    await check_write_scope(db, user_id)
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, user_id)
    except migration_service.OwnerMigrationRequired as exc:
        raise PlanConflict(str(exc)) from exc
    existing = await db.scalar(
        select(PersonalPlan).where(
            PersonalPlan.user_id == user_id, PersonalPlan.request_key == str(data.request_key)
        )
    )
    actions = await _normalize_actions(
        data.actions, data.week_start, data.goal_ids, str(data.request_key)
    )
    if existing is not None:
        if existing.deleted_at is not None:
            raise PlanConflict("该计划已删除")
        if (
            existing.week_start != data.week_start
            or existing.actions != actions
            or existing.goal_ids != list(dict.fromkeys(data.goal_ids))
        ):
            raise PlanConflict("本次保存请求已用于其他计划")
        # B28：成功结果重试不再重跑版本校验，避免版本变化把同 payload 变成冲突。
        return await _plan_view(db, user_id, existing)
    feasibility, conflicts, _ = await _validate(
        db, user_id, data.week_start, actions, data.goal_ids,
        data.revisions, data.replaces,
    )
    row = PersonalPlan(
        id=str(uuid4()),
        user_id=user_id,
        request_key=str(data.request_key),
        logical_key=str(uuid4()),
        week_start=data.week_start,
        revision=1,
        status="draft",
        goal_ids=list(dict.fromkeys(data.goal_ids)),
        actions=actions,
        # K01/F1: a plan writer always declares its authority. A draft saved
        # directly here is the user's own manual plan; model/advice adoption
        # overrides these fields in the same transaction with real evidence.
        input_revision_set={
            **data.revisions.model_dump(),
            "provenance": "manual_independent",
            "evidence_version": "1",
            "evidence_refs": [],
        },
        feasibility=feasibility,
        created_at=_now(),
    )
    db.add(row)
    await db.flush()
    result = await _plan_view(db, user_id, row)
    result.conflicts = conflicts
    return result


async def update_draft(db: AsyncSession, user_id: str, data: PlanDraftUpdate) -> PlanRead:
    await check_write_scope(db, user_id)
    current = await db.get(PersonalPlan, data.plan_id)
    if current is None or current.user_id != user_id or current.deleted_at is not None:
        raise LookupError("找不到该计划版本")
    if current.revision != data.revision:
        raise PlanConflict("计划已更新，请重新读取后再提交")
    await _require_current_version(db, current)
    if current.status not in {"draft", "paused"}:
        raise PlanConflict("请编辑当前草稿或暂停后的计划")

    # S06：手工修订与 AI 修订共用稳定行动身份保护。已有实际投入的行动及其
    # 前置行动不能在普通编辑中被静默移除，也不能借用其他计划的历史 action_id。
    logs = await _lineage_logs(db, user_id, current.logical_key)
    retired = set(data.retired_action_ids)
    keep = {log.action_id for log in logs} - retired
    existing = {item["id"]: item for item in current.actions}
    queue = list(keep)
    while queue:
        identifier = queue.pop()
        action = existing.get(identifier)
        if action is None:
            continue
        for predecessor in action.get("depends_on") or []:
            if predecessor not in keep:
                keep.add(predecessor)
                queue.append(predecessor)
    for identifier, action in existing.items():
        if identifier in keep and not set(action.get("goal_ids") or []) <= set(data.goal_ids):
            raise PlanConflict("请保留已有实际投入关联的目标")
    submitted = {str(item.id) for item in data.actions if item.id is not None}
    other_plans = await db.scalars(select(PersonalPlan).where(
        PersonalPlan.user_id == user_id,
        PersonalPlan.logical_key != current.logical_key,
        PersonalPlan.week_start == current.week_start,
        PersonalPlan.deleted_at.is_(None),
    ))
    foreign_ids = {
        action["id"] for plan in other_plans for action in plan.actions
    }
    if submitted & foreign_ids:
        raise PlanConflict("行动 ID 只能从同一计划的合法版本中复用")
    merged = [item for item in data.actions if str(item.id or "") not in retired]
    present = {str(item.id) for item in merged if item.id is not None}
    for identifier in keep:
        if identifier in present:
            continue
        action = existing.get(identifier)
        if action is None:
            continue
        merged.append(PlanActionInput(
            id=identifier, title=action["title"],
            goal_ids=list(action.get("goal_ids") or []),
            planned_minutes=action["planned_minutes"],
            week_start=current.week_start,
            depends_on=list(action.get("depends_on") or []),
            due_date=(
                date.fromisoformat(action["due_date"]) if action.get("due_date") else None
            ),
            expected_outcome=str(action.get("expected_outcome") or ""),
            milestone_id=action.get("milestone_id"),
            origin=action.get("origin", "manual"),
        ))
    actions = await _normalize_actions(merged, current.week_start, data.goal_ids)
    feasibility, conflicts, _ = await _validate(
        db, user_id, current.week_start, actions, data.goal_ids,
        data.revisions, [], exclude_id=current.id,
    )
    current.status = "superseded"
    version = PersonalPlan(
        id=str(uuid4()),
        user_id=user_id,
        request_key=str(uuid4()),
        logical_key=current.logical_key,
        week_start=current.week_start,
        revision=current.revision + 1,
        status="draft",
        goal_ids=list(dict.fromkeys(data.goal_ids)),
        actions=actions,
        input_revision_set=data.revisions.model_dump(),
        feasibility=feasibility,
        created_at=_now(),
    )
    version.field_provenance = provenance.keep_unchanged(
        current.field_provenance,
        _plan_value_map(current),
        _plan_value_map(version),
    )
    db.add(version)
    await db.flush()
    await _carry_input_set(db, current, version, business=data.revisions.model_dump())
    result = await _plan_view(db, user_id, version)
    result.conflicts = conflicts
    return result


async def _require_current_version(db: AsyncSession, row: PersonalPlan) -> None:
    newer_id = await db.scalar(select(PersonalPlan.id).where(
        PersonalPlan.user_id == row.user_id,
        PersonalPlan.logical_key == row.logical_key,
        PersonalPlan.revision > row.revision,
    ).limit(1))
    if newer_id is not None:
        raise PlanConflict("已有更新的计划版本，请重新读取")


async def _activation_replacements(
    db: AsyncSession, row: PersonalPlan, requested: list[str],
) -> list[str]:
    await _require_current_version(db, row)
    if row.status != "draft":
        raise PlanConflict("只有当前草稿可以激活")
    active = await db.scalars(select(PersonalPlan).where(
        PersonalPlan.user_id == row.user_id,
        PersonalPlan.logical_key == row.logical_key,
        PersonalPlan.week_start == row.week_start,
        PersonalPlan.status == "active",
        PersonalPlan.deleted_at.is_(None),
    ))
    ids = {action["id"] for plan in active for action in plan.actions}
    if set(requested) - ids:
        raise PlanConflict("只能替换同一计划的活动行动")
    return sorted(ids)


async def _commit_activation(db: AsyncSession, row: PersonalPlan, revisions: PlanRevisions) -> None:
    await db.execute(update(PersonalPlan).where(
        PersonalPlan.user_id == row.user_id,
        PersonalPlan.logical_key == row.logical_key,
        PersonalPlan.status == "active",
    ).values(status="superseded"))
    ledger = await _ledger(db, row.user_id, row.week_start)
    await _bump_ledger(db, row.user_id, ledger)
    row.status = "active"
    row.was_activated = True
    row.feasibility = "feasible"
    # Activation keeps the full authority (evidence, provenance, Advice receipt);
    # it is not a chance to forget why the draft was constrained.
    prior = row.input_revision_set or {}
    carried = dict(revisions.model_dump())
    for key in (
        "evidence_refs", "provenance", "advice", "evidence_version",
        "authority_status", "authority_migration",
    ):
        if key in prior:
            carried[key] = prior[key]
    row.input_revision_set = carried
    await db.flush()


async def activate(db: AsyncSession, user_id: str, data: PlanActivate) -> PlanRead:
    await check_write_scope(db, user_id)
    row = await db.get(PersonalPlan, data.plan_id)
    if row is None or row.user_id != user_id or row.deleted_at is not None:
        raise LookupError("找不到该计划版本")
    if row.revision != data.revision:
        raise PlanConflict("计划已更新，请重新读取后再提交")
    inputs = row.input_revision_set or {}
    evidence = _cognition_refs(inputs.get("evidence_refs"))
    if inputs.get("authority_status") == "needs_review":
        raise PlanConflict("该计划的来源尚未核实，不能激活；请重新生成新版本")
    if inputs.get("provenance") == "derived" and not evidence:
        # D3: a plan declared as derived from advice but carrying no cognition
        # input is ungrounded; mutable capacity/ledger refs do not count.
        raise PlanConflict("派生计划缺少认知依据，请重新从建议采纳")
    if evidence:
        # One gate for first activation, edit and resume: only cognition edges
        # are immutable authority. Ledger/capacity are re-validated by _validate.
        if not await inputs_current(db, row):
            raise PlanConflict("认知依据已失效，请重新核对后再激活")
        from app.services import personal_dependency as dependency

        try:
            await dependency.assert_registered(
                db, user_id, "plan", row.id, evidence_version(row), evidence,
            )
        except ValueError as exc:
            raise PlanConflict(str(exc)) from exc
    replaces = await _activation_replacements(db, row, data.replaces)
    feasibility, conflicts, _ = await _validate(
        db, user_id, row.week_start, row.actions, row.goal_ids,
        data.revisions, replaces, exclude_id=row.id, replacing_lineage=row.logical_key,
    )
    if feasibility != "feasible":
        raise PlanConflict("；".join(conflicts) or "计划暂不可激活")
    await _commit_activation(db, row, data.revisions)
    return await _plan_view(db, user_id, row)


async def change_status(db: AsyncSession, user_id: str, data: PlanStatusInput) -> PlanRead:
    await check_write_scope(db, user_id)
    row = await db.get(PersonalPlan, data.plan_id)
    if row is None or row.user_id != user_id or row.deleted_at is not None:
        raise LookupError("找不到该计划版本")
    if row.revision != data.revision:
        raise PlanConflict("计划已更新，请重新读取后再提交")
    await _require_current_version(db, row)
    inputs_ok = False
    if data.status == "active":
        if row.status != "paused":
            raise PlanConflict("只有暂停的计划可以恢复")
        # Resume is a re-activation: the same cognition and ledger gates as a
        # first activation apply. A paused plan whose evidence was invalidated
        # may not be revived just because the ledger still has capacity.
        inputs = row.input_revision_set or {}
        evidence = _cognition_refs(inputs.get("evidence_refs"))
        if inputs.get("authority_status") == "needs_review":
            raise PlanConflict("该计划的来源尚未核实，不能恢复；请重新生成新版本")
        if inputs.get("provenance") == "derived" and not evidence:
            raise PlanConflict("派生计划缺少认知依据，请重新从建议采纳")
        inputs_ok = await inputs_current(db, row)
        if evidence and not inputs_ok:
            raise PlanConflict("认知依据已失效，请重新核对后再恢复")
        feasibility, conflicts, _ = await _validate(
            db, user_id, row.week_start, row.actions, row.goal_ids,
            data.revisions, [], exclude_id=row.id,
        )
        if feasibility != "feasible":
            raise PlanConflict("；".join(conflicts) or "恢复前请重新调整计划")
    elif row.status != "active" and not (row.status == "paused" and data.status == "cancelled"):
        raise PlanConflict("只有已激活的计划可以暂停或取消")
    ledger = await _ledger(db, user_id, row.week_start)
    await _bump_ledger(db, user_id, ledger)
    row.status = data.status
    if data.status == "active":
        row.was_activated = True
    row.revision += 1
    row.feasibility = "feasible" if data.status == "active" else row.feasibility
    # Status transitions advance only the ENTITY revision. Evidence edges are
    # bound to the stable evidence_version and remain untouched; re-registering
    # them here would create a fresh grant on every pause/resume (and could
    # launder invalidated inputs). `inputs_ok` gates resume, nothing more.
    await db.flush()
    return await _plan_view(db, user_id, row)


async def log_progress(db: AsyncSession, user_id: str, data: PlanProgress) -> PlanRead:
    await check_write_scope(db, user_id)
    # B29：幂等检测必须先于版本/状态校验，响应丢失后重试不能被过期版本拒绝。
    previous = await db.scalar(
        select(PersonalPlanLog).where(
            PersonalPlanLog.user_id == user_id,
            PersonalPlanLog.request_key == str(data.request_key),
        )
    )
    row = await db.get(PersonalPlan, data.plan_id)
    if row is None or row.user_id != user_id or row.deleted_at is not None:
        if previous is None:
            raise LookupError("找不到该计划版本")
        row = await db.get(PersonalPlan, previous.plan_id)
        if row is None or row.user_id != user_id:
            raise LookupError("找不到该计划版本")
    if previous is not None:
        original = previous.edits[0]["before"] if previous.edits else _progress_fields(previous)
        if (
            previous.plan_id != data.plan_id
            or previous.action_id != str(data.action_id)
            or original != _progress_fields(data)
        ):
            raise PlanConflict("本次保存请求已用于其他投入记录")
        return await _plan_view(db, user_id, row)
    if row.status != "active":
        if not data.historical or not _can_record_history(
            row, await _logs(db, user_id, [row.id]),
        ):
            raise PlanConflict("请选择已激活的计划，或明确补记历史投入")
    if row.revision != data.revision:
        raise PlanConflict("计划已更新，请重新读取后再提交")
    ledger = await _ledger(db, user_id, row.week_start)
    if ledger.revision != data.revisions.ledger_revision:
        raise PlanConflict("本周时间安排已变化，请重新读取还可安排的时间后再提交")
    current_week = await weeks.read_week(db, user_id, row.week_start)
    if current_week.revision != data.revisions.capacity_revision:
        raise PlanConflict("本周计划已更新，请重新读取后再提交")
    action = next((item for item in row.actions if item["id"] == str(data.action_id)), None)
    if action is None:
        raise LookupError("找不到该计划行动")
    action_week = date.fromisoformat(action["week_start"])
    window = await calendar.require_start(db, user_id, action_week)
    if not action_week <= data.occurred_on < window.week_end:
        raise PlanConflict("投入日期须在行动所属周内")
    db.add(
        PersonalPlanLog(
            id=str(uuid4()),
            user_id=user_id,
            plan_id=row.id,
            action_id=str(data.action_id),
            request_key=str(data.request_key),
            occurred_on=data.occurred_on,
            actual_minutes=data.actual_minutes,
            outcome=data.outcome,
            completed=data.completed,
            created_at=_now(),
        )
    )
    if row.status == "active":
        row.revision += 1
    await _bump_ledger(db, user_id, ledger)
    await db.flush()
    return await _plan_view(db, user_id, row)


def _progress_fields(entry) -> dict:
    return {
        "occurred_on": entry.occurred_on.isoformat(),
        "actual_minutes": entry.actual_minutes,
        "outcome": entry.outcome,
        "completed": entry.completed,
    }


def _progress_view(log: PersonalPlanLog, actions: list[dict]) -> PlanProgressRead:
    title = next((item["title"] for item in actions if item["id"] == log.action_id), "历史行动")
    return PlanProgressRead(
        id=log.id, plan_id=log.plan_id, action_id=log.action_id,
        action_title=title, revision=log.revision, withdrawn=log.withdrawn, **_progress_fields(log),
    )


async def list_progress(
    db: AsyncSession, user_id: str, plan_id: str, *, limit: int, offset: int,
) -> list[PlanProgressRead]:
    plan = await db.get(PersonalPlan, plan_id)
    if plan is None or plan.user_id != user_id or plan.deleted_at is not None:
        raise LookupError("找不到该计划版本")
    rows = await db.execute(select(PersonalPlanLog, PersonalPlan.actions).join(
        PersonalPlan, PersonalPlan.id == PersonalPlanLog.plan_id,
    ).where(
        PersonalPlanLog.user_id == user_id,
        PersonalPlan.user_id == user_id,
        PersonalPlan.logical_key == plan.logical_key,
        PersonalPlan.deleted_at.is_(None),
    ).order_by(
        PersonalPlanLog.occurred_on.desc(), PersonalPlanLog.created_at.desc(), PersonalPlanLog.id,
    ).offset(offset).limit(limit))
    return [_progress_view(log, actions) for log, actions in rows]


async def amend_progress(
    db: AsyncSession, user_id: str, plan_id: str, log_id: str, data: PlanProgressUpdate,
) -> PlanProgressRead:
    await check_write_scope(db, user_id)
    plan = await db.get(PersonalPlan, plan_id)
    log = await db.get(PersonalPlanLog, log_id)
    if (
        plan is None or plan.user_id != user_id or plan.deleted_at is not None
        or log is None or log.user_id != user_id or log.plan_id != plan.id
    ):
        raise LookupError("找不到该计划的实际投入")
    request_key = str(data.request_key)
    replacement = data.entry.model_dump(mode="json") if data.entry is not None else None
    previous = next((edit for edit in log.edits if edit["request_key"] == request_key), None)
    if previous is not None:
        if previous["after"] != replacement:
            raise PlanConflict("本次更正请求已用于其他内容")
        return _progress_view(log, plan.actions)
    if log.withdrawn or log.revision != data.revision:
        raise PlanConflict("这条投入已更新或撤回，请重新读取")
    ledger = await _ledger(db, user_id, plan.week_start)
    if ledger.revision != data.ledger_revision:
        raise PlanConflict("本周时间安排已变化，请重新读取还可安排的时间后再提交")
    if data.entry and not (
        plan.week_start <= data.entry.occurred_on
        < (await calendar.require_start(db, user_id, plan.week_start)).week_end
    ):
        raise PlanConflict("投入日期须在行动所属周内")
    now = _now()
    log.edits = [*log.edits, {
        "request_key": request_key, "edited_at": now.isoformat(),
        "before": _progress_fields(log), "after": replacement,
    }]
    if data.entry is None:
        log.withdrawn = True
    else:
        for field, value in data.entry.model_dump().items():
            setattr(log, field, value)
    log.revision += 1
    await _bump_ledger(db, user_id, ledger)
    ledger.updated_at = now
    await db.flush()
    return _progress_view(log, plan.actions)


async def adopt_career_learning(
    db: AsyncSession, user_id: str, data: CareerAdoption
) -> PlanRead:
    """显式将职业学习步骤纳入通用账本；历史整小时只作展示，不复制为实际分钟。"""

    await check_write_scope(db, user_id)
    learning = await db.get(LearningProgress, data.learning_id)
    if learning is None or learning.user_id != user_id:
        raise LookupError("找不到该学习记录")
    row = await db.get(PersonalPlan, data.plan_id)
    if row is None or row.user_id != user_id or row.deleted_at is not None:
        raise LookupError("找不到该计划版本")
    if row.revision != data.revision or row.status == "active":
        raise PlanConflict("请在未激活的计划版本中纳入学习步骤")
    if not await inputs_current(db, row):
        raise PlanConflict("该计划的认知依据已失效，请重新核对后再纳入学习步骤")
    if data.goal_id not in row.goal_ids:
        raise PlanConflict("请先将该目标加入计划")
    action_id = str(uuid5(NAMESPACE_URL, f"lifelens:learning:{learning.id}"))
    actions = [
        {
            "id": action["id"],
            "title": action["title"],
            "goal_ids": list(action.get("goal_ids") or []),
            "planned_minutes": action["planned_minutes"],
            "week_start": action["week_start"],
            "depends_on": list(action.get("depends_on") or []),
            "due_date": action.get("due_date"),
            "origin": action.get("origin", "manual"),
        }
        for action in row.actions
    ]
    if any(action["id"] == action_id for action in actions):
        raise PlanConflict("该学习步骤已纳入计划")
    actions.append(
        {
            "id": action_id,
            "title": data.title,
            "goal_ids": [data.goal_id],
            "planned_minutes": data.planned_minutes,
            "week_start": data.week_start.isoformat(),
            "depends_on": [],
            "due_date": None,
            "origin": "career_learning",
        }
    )
    feasibility, conflicts, _ = await _validate(
        db, user_id, row.week_start, actions, row.goal_ids, data.revisions, [],
        exclude_id=row.id,
    )
    row.status = "superseded"
    version = PersonalPlan(
        id=str(uuid4()),
        user_id=user_id,
        request_key=str(data.request_key),
        logical_key=row.logical_key,
        week_start=row.week_start,
        revision=row.revision + 1,
        status="draft",
        goal_ids=list(row.goal_ids),
        actions=actions,
        input_revision_set=data.revisions.model_dump(),
        feasibility=feasibility,
        created_at=_now(),
    )
    version.field_provenance = row.field_provenance
    db.add(version)
    await db.flush()
    await _carry_input_set(db, row, version, business=data.revisions.model_dump())
    result = await _plan_view(db, user_id, version)
    result.conflicts = conflicts
    return result


async def activate_career_learning(
    db: AsyncSession, user_id: str, data: CareerActivation,
) -> PlanRead:
    """Activate one career-learning step through the same weekly ledger as manual plans.

    The original career page and the Agent both call this service. Identical
    activations are idempotent by learning step; a conflicting duplicate is
    refused instead of bypassing the shared resource check.
    """

    await check_write_scope(db, user_id)
    await calendar.require_start(db, user_id, data.week_start)
    learning = await db.get(LearningProgress, data.learning_id)
    if learning is None or learning.user_id != user_id:
        raise LookupError("找不到该学习记录")
    goal = await _goal_by_id(db, user_id, data.goal_id)
    if goal is None or goal.status not in ACTIVE_GOAL_STATUSES:
        raise PlanConflict("请先选择可用于排期的目标")
    if data.revisions.goal_revisions.get(goal.id) != goal.revision:
        raise PlanConflict("目标已更新，请重新读取后再提交")

    action_id = str(uuid5(NAMESPACE_URL, f"lifelens:learning:{learning.id}"))
    active = list(
        await db.scalars(
            select(PersonalPlan).where(
                PersonalPlan.user_id == user_id,
                PersonalPlan.week_start == data.week_start,
                PersonalPlan.status == "active",
                PersonalPlan.deleted_at.is_(None),
            )
        )
    )
    for plan in active:
        for action in plan.actions:
            if action.get("id") != action_id:
                continue
            if (
                action.get("title") == data.title
                and action.get("planned_minutes") == data.planned_minutes
                and data.goal_id in (action.get("goal_ids") or [])
                and action.get("week_start") == data.week_start.isoformat()
            ):
                return await _plan_view(db, user_id, plan)
            raise PlanConflict("该学习步骤已以不同内容激活，请先调整原计划")

    if data.plan_id:
        plan = await db.get(PersonalPlan, data.plan_id)
        if plan is None or plan.user_id != user_id or plan.deleted_at is not None:
            raise LookupError("找不到该计划版本")
        if data.plan_revision is not None and plan.revision != data.plan_revision:
            raise PlanConflict("计划已更新，请重新读取后再提交")
        if plan.status != "draft":
            raise PlanConflict("请选择未激活的计划版本")
        if not await inputs_current(db, plan):
            raise PlanConflict("该计划的认知依据已失效，请重新核对后再激活")
        if plan.week_start != data.week_start:
            raise PlanConflict("计划周窗口与学习步骤不一致")
        goal_ids = list(dict.fromkeys([*plan.goal_ids, data.goal_id]))
        actions = [dict(action) for action in plan.actions]
        logical_key = plan.logical_key
    else:
        existing = await db.scalar(
            select(PersonalPlan).where(
                PersonalPlan.user_id == user_id,
                PersonalPlan.request_key == str(data.request_key),
            )
        )
        if existing is not None and existing.deleted_at is None:
            if existing.status != "draft" or existing.week_start != data.week_start:
                raise PlanConflict("本次激活请求已用于其他计划")
            plan = existing
            goal_ids = list(dict.fromkeys([*existing.goal_ids, data.goal_id]))
            actions = [dict(action) for action in existing.actions]
            logical_key = existing.logical_key
        else:
            plan = None
            goal_ids = [data.goal_id]
            actions = []
            logical_key = str(uuid4())

    replaces = await _activation_replacements(db, plan, []) if plan is not None else []
    if any(action.get("id") == action_id for action in actions):
        raise PlanConflict("该学习步骤已纳入当前计划")
    actions.append({
        "id": action_id,
        "title": data.title,
        "goal_ids": [data.goal_id],
        "planned_minutes": data.planned_minutes,
        "week_start": data.week_start.isoformat(),
        "depends_on": [],
        "due_date": None,
        "origin": "career_learning",
    })

    feasibility, conflicts, _ = await _validate(
        db, user_id, data.week_start, actions, goal_ids,
        data.revisions, replaces, replacing_lineage=logical_key,
    )
    if feasibility != "feasible":
        raise PlanConflict("；".join(conflicts) or "该学习步骤暂不能激活")

    if plan is None:
        plan = PersonalPlan(
            id=str(uuid4()),
            user_id=user_id,
            request_key=str(data.request_key),
            logical_key=logical_key,
            week_start=data.week_start,
            revision=1,
            status="draft",
            goal_ids=[],
            actions=[],
            input_revision_set={
                "provenance": "manual_independent",
                "evidence_version": "1",
                "evidence_refs": [],
            },
            feasibility="feasible",
            created_at=_now(),
        )
        db.add(plan)
    plan.goal_ids = goal_ids
    plan.actions = actions
    await _commit_activation(db, plan, data.revisions)
    return await _plan_view(db, user_id, plan)


async def export_planning_data(db: AsyncSession, user_id: str) -> list[dict]:
    models = (
        PersonalGoal, PersonalGoalVersion, PersonalDecision, PersonalPlan, PersonalPlanLog,
        PersonalPlanLedger,
    )
    result = {}
    for model in models:
        query = select(model).where(model.user_id == user_id)
        if model in (PersonalGoal, PersonalDecision, PersonalPlan):
            query = query.where(model.deleted_at.is_(None))
        rows = await db.scalars(query)
        result[model.__tablename__] = [
            {column.name: getattr(row, column.name) for column in model.__table__.columns}
            for row in rows
        ]
    tasks = await db.scalars(select(PersonalDecisionModelTask).where(
        PersonalDecisionModelTask.user_id == user_id,
    ))
    result[PersonalDecisionModelTask.__tablename__] = [
        {
            "id": task.id, "decision_id": task.decision_id,
            "decision_revision": task.decision_revision, "operation": task.operation,
            "authorization": {
                key: value for key, value in task.authorization.items()
                if key not in {
                    "result_digest", "applied_targets", "saved_result", "source_snapshot",
                }
            },
            "status": task.status, "usage": task.usage, "created_at": task.created_at,
            "expires_at": task.expires_at,
        }
        for task in tasks
    ]
    return [result]


async def purge_planning(db: AsyncSession, user_id: str) -> None:
    for model in (
        PersonalDecisionModelTask, PersonalPlanLog, PersonalPlan, PersonalPlanLedger,
        PersonalDecision, PersonalGoalVersion, PersonalGoal,
    ):
        await db.execute(delete(model).where(model.user_id == user_id))


K01_MIGRATION_STEP = "k01-plan-authority-v1"

_K01_COUNTERS = (
    "plans", "deleted_skipped", "already_classified",
    "validated_current", "validated_invalidated", "validated_manual",
    "validated_inconsistent",
    "migrated_current", "migrated_invalidated", "migrated_manual_independent",
    "needs_review_ambiguous", "needs_review_missing_edges",
    "needs_review_advice_only", "needs_review_mixed_state",
)


def _plan_ref_key(ref: object) -> tuple[str, str, str] | None:
    if not isinstance(ref, dict):
        return None
    kind, source_id = ref.get("kind"), ref.get("source_id")
    if not kind or not source_id:
        return None
    return (
        str(kind),
        str(source_id),
        str(ref.get("source_version") or "0"),
    )


def _plan_edge_keys(edges: list) -> set[tuple[str, str, str]]:
    return {
        (str(edge.parent_kind), str(edge.parent_id), str(edge.parent_version))
        for edge in edges
    }


def _plan_group_state(edges: list) -> str:
    states = {str(edge.state) for edge in edges}
    if states == {"active"}:
        return "active"
    if states == {"invalidated"}:
        return "invalidated"
    return "mixed"


def _validate_explicit_plan_authority(auth: dict, edges: list, version: str) -> str:
    """Classify an explicit authority against its real edges (read-only)."""
    refs = list(auth.get("evidence_refs") or [])
    ref_keys = [_plan_ref_key(ref) for ref in refs]
    if any(key is None for key in ref_keys):
        return "inconsistent"
    if auth.get("provenance") == "manual_independent":
        if refs or any(edge.state == "active" for edge in edges):
            return "inconsistent"
        return "manual"
    group = [edge for edge in edges if str(edge.child_version) == str(version)]
    if not refs or not group:
        return "inconsistent"
    if _plan_edge_keys(group) != set(ref_keys):
        return "inconsistent"
    state = _plan_group_state(group)
    if state == "active":
        return "current"
    if state == "invalidated":
        return "invalidated"
    return "inconsistent"


async def _model_adopted_plan_ids(db: AsyncSession, user_id: str) -> set[str]:
    """Plan ids with a trace of model adoption in a legacy/model task."""
    from app.models.personal_planning import PersonalDecisionModelTask

    adopted: set[str] = set()
    tasks = await db.scalars(select(PersonalDecisionModelTask).where(
        PersonalDecisionModelTask.user_id == user_id,
    ))
    for task in tasks:
        auth = task.authorization or {}
        for key in ("applied_plan", "adopted_plan_id"):
            value = auth.get(key)
            if value:
                adopted.add(str(value))
        saved = auth.get("saved_result")
        if isinstance(saved, dict) and saved.get("adopted_plan_id"):
            adopted.add(str(saved["adopted_plan_id"]))
    return adopted


async def migrate_plan_authority(db: AsyncSession, user_id: str) -> dict:
    """F5/K01: give legacy plans a stable authority without inventing grants.

    Rules (spec §4.2):
    * Rows with an explicit ``evidence_version`` are validated against their
      real edges and frozen refs. Those that are inconsistent are quarantined
      (``authority_status=needs_review``); no edge is rebuilt active.
    * Rows without a version are classified only when the evidence set is
      unique and consistent (frozen refs or historical edges). The chosen
      version keeps EVERY old edge state; if any old edge was invalidated or
      mixed, the row is marked needs_review and no active edge is created.
    * Multiple versions, missing edges, advice/model traces without evidence, or
      unprovable provenance are quarantined (never auto-independent).
    * Only a row with no refs, no edges, no advice and no model-adoption trace
      is classified ``manual_independent``.
    * A body-free ``authority_migration`` marker makes the classification
      idempotent: repeated runs never change the decision or revive history.
    """
    from app.models.personal_dependency import PersonalDependency

    plans = list(await db.scalars(
        select(PersonalPlan).where(PersonalPlan.user_id == user_id)
        .order_by(PersonalPlan.created_at, PersonalPlan.id)
    ))
    plan_ids = [plan.id for plan in plans]
    edges: list = []
    if plan_ids:
        edges = list(await db.scalars(
            select(PersonalDependency).where(
                PersonalDependency.owner_id == user_id,
                PersonalDependency.child_kind == "plan",
                PersonalDependency.child_id.in_(plan_ids),
            )
        ))
    by_plan: dict[str, list] = {}
    for edge in edges:
        by_plan.setdefault(edge.child_id, []).append(edge)
    adopted = await _model_adopted_plan_ids(db, user_id)
    stats = {key: 0 for key in _K01_COUNTERS}

    def _record(
        auth: dict, cls: str, *, reason: str,
        version: str | None = None, refs: list | None = None,
        provenance: str | None = None, status: str | None = None,
    ) -> None:
        if version is not None:
            auth["evidence_version"] = version
        if refs is not None:
            auth["evidence_refs"] = refs
        if provenance is not None:
            auth["provenance"] = provenance
        if status is not None:
            auth["authority_status"] = status
        auth["authority_migration"] = {
            "step": K01_MIGRATION_STEP, "class": cls, "reason": reason,
        }
        plan.input_revision_set = auth

    for plan in plans:
        if plan.deleted_at is not None:
            stats["deleted_skipped"] += 1
            continue
        stats["plans"] += 1
        auth = dict(plan.input_revision_set or {})
        prior_marker = auth.get("authority_migration")
        if (
            isinstance(prior_marker, dict)
            and prior_marker.get("step") == K01_MIGRATION_STEP
        ):
            stats["already_classified"] += 1
            continue
        plan_edges = by_plan.get(plan.id, [])
        explicit = auth.get("evidence_version")
        if explicit:
            outcome = _validate_explicit_plan_authority(auth, plan_edges, str(explicit))
            if outcome == "manual":
                stats["validated_manual"] += 1
                continue
            if outcome == "current":
                stats["validated_current"] += 1
                continue
            if outcome == "invalidated":
                stats["validated_invalidated"] += 1
                continue
            stats["validated_inconsistent"] += 1
            if auth.get("authority_status") != "needs_review":
                _record(
                    auth, "existing_inconsistent",
                    reason="已有 evidence_version 与依赖边或引用不一致，隔离待重核",
                    status="needs_review",
                )
            continue

        frozen = list(auth.get("evidence_refs") or [])
        frozen_keys = [_plan_ref_key(ref) for ref in frozen]
        groups: dict[str, list] = {}
        for edge in plan_edges:
            groups.setdefault(str(edge.child_version), []).append(edge)
        has_advice = bool(auth.get("advice")) or plan.id in adopted
        provenance = auth.get("provenance")

        if frozen:
            if any(key is None for key in frozen_keys):
                stats["needs_review_missing_edges"] += 1
                _record(
                    auth, "frozen_ref_invalid",
                    reason="冻结输入引用无法解析，隔离待重核",
                    provenance="derived", status="needs_review",
                )
                continue
            wanted = set(frozen_keys)
            candidates = [
                version for version, group in groups.items()
                if _plan_edge_keys(group) == wanted
            ]
            if len(candidates) > 1:
                stats["needs_review_ambiguous"] += 1
                _record(
                    auth, "ambiguous_versions",
                    reason="存在多个一致的依赖版本组，无法唯一确定历史授权版本",
                    provenance="derived", status="needs_review",
                )
                continue
            if not candidates:
                stats["needs_review_missing_edges"] += 1
                _record(
                    auth, "missing_edges",
                    reason="冻结输入缺少对应依赖边，不重建为活动授权",
                    provenance="derived", status="needs_review",
                )
                continue
            version = candidates[0]
            state = _plan_group_state(groups[version])
            if state == "active":
                stats["migrated_current"] += 1
                _record(
                    auth, "frozen_current",
                    reason="冻结输入与唯一活动依赖边组一致",
                    version=version, provenance="derived",
                )
            elif state == "invalidated":
                stats["migrated_invalidated"] += 1
                _record(
                    auth, "frozen_invalidated",
                    reason="唯一依赖边组已失效，保留失效状态并隔离待重核",
                    version=version, provenance="derived", status="needs_review",
                )
            else:
                stats["needs_review_mixed_state"] += 1
                _record(
                    auth, "mixed_edges",
                    reason="依赖边状态混合，保留历史但不作为当前依据",
                    version=version, provenance="derived", status="needs_review",
                )
            continue

        if groups:
            if len(groups) > 1:
                stats["needs_review_ambiguous"] += 1
                _record(
                    auth, "ambiguous_versions",
                    reason="同一计划存在多个依赖版本组，无法唯一确定当前授权",
                    provenance="derived", status="needs_review",
                )
                continue
            version, group = next(iter(groups.items()))
            refs = [
                {"kind": kind, "source_id": source_id, "source_version": ref_version}
                for kind, source_id, ref_version in sorted(_plan_edge_keys(group))
            ]
            state = _plan_group_state(group)
            if state == "active":
                stats["migrated_current"] += 1
                _record(
                    auth, "edges_current",
                    reason="按唯一历史依赖边组重建稳定版本与引用",
                    version=version, refs=refs, provenance="derived",
                )
            elif state == "invalidated":
                stats["migrated_invalidated"] += 1
                _record(
                    auth, "edges_invalidated",
                    reason="唯一历史依赖边组已失效，保留失效状态并隔离待重核",
                    version=version, refs=refs, provenance="derived",
                    status="needs_review",
                )
            else:
                stats["needs_review_mixed_state"] += 1
                _record(
                    auth, "mixed_edges",
                    reason="依赖边状态混合，保留历史但不作为当前依据",
                    version=version, refs=refs, provenance="derived",
                    status="needs_review",
                )
            continue

        if has_advice or provenance in ("derived", "dependent"):
            stats["needs_review_advice_only"] += 1
            _record(
                auth, "advice_without_evidence",
                reason="存在建议/派生标记但无可用证据与依赖边，隔离待重核",
                provenance="derived", status="needs_review",
            )
            continue
        if provenance in (None, "", "legacy_unknown", "manual_independent"):
            stats["migrated_manual_independent"] += 1
            _record(
                auth, "manual_independent",
                reason="无证据引用、无依赖边、无建议回执或模型采纳记录，判为直接人工计划",
                version="1", refs=[], provenance="manual_independent",
            )
            continue
        stats["needs_review_advice_only"] += 1
        _record(
            auth, "unknown_provenance",
            reason="未知来源标记且无证据，隔离待重核",
            provenance="derived", status="needs_review",
        )

    await db.flush()
    return stats


async def plan_authority_summary(db: AsyncSession, user_id: str) -> dict:
    """Read-only classification summary used by the upgrade reconciliation."""
    plans = list(await db.scalars(
        select(PersonalPlan).where(
            PersonalPlan.user_id == user_id,
            PersonalPlan.deleted_at.is_(None),
        )
    ))
    summary = {
        "total": len(plans),
        "stable": 0,
        "manual_independent": 0,
        "needs_review": 0,
        "legacy_unclassified": 0,
    }
    for plan in plans:
        auth = plan.input_revision_set or {}
        if auth.get("authority_status") == "needs_review":
            summary["needs_review"] += 1
        elif auth.get("evidence_version"):
            refs = auth.get("evidence_refs") or []
            if auth.get("provenance") == "manual_independent" and not refs:
                summary["manual_independent"] += 1
            elif auth.get("provenance") == "derived" and not refs:
                summary["needs_review"] += 1
            else:
                summary["stable"] += 1
        elif (
            isinstance(auth.get("authority_migration"), dict)
            and auth["authority_migration"].get("step") == K01_MIGRATION_STEP
        ):
            summary["needs_review"] += 1
        else:
            summary["legacy_unclassified"] += 1
    return summary
