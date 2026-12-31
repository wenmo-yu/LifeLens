from datetime import UTC, date, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_calendar import PersonalCalendarRule
from app.models.personal_week import PersonalWeek, PersonalWeekLog, PersonalWeekVersion
from app.runtime.store import check_write_scope
from app.schemas.personal_week import (
    WeekActionRead,
    WeekActual,
    WeekActualWithdrawal,
    WeekAdjustment,
    WeekCapacity,
    WeekLogRead,
    WeekPlan,
    WeekRead,
    WeekSource,
    WeekVersionRead,
)
from app.services import personal_calendar as calendar
from app.services.personal_record import RecordConflict, read_record


async def _latest_version(
    db: AsyncSession,
    user_id: str,
    week: date,
    revision: int,
) -> PersonalWeekVersion | None:
    return await db.scalar(
        select(PersonalWeekVersion)
        .where(
            PersonalWeekVersion.user_id == user_id,
            PersonalWeekVersion.week_start == week,
            PersonalWeekVersion.revision <= revision,
        )
        .order_by(PersonalWeekVersion.revision.desc())
        .limit(1)
    )


def _log_view(row: PersonalWeekLog) -> WeekLogRead:
    return WeekLogRead(
        revision=row.revision,
        action_id=row.action_id,
        occurred_on=row.occurred_on,
        actual_minutes=row.actual_minutes,
        outcome=row.outcome,
        completed=row.completed,
    )


def _action_view(actions: list[dict], logs: list[WeekLogRead]) -> list[WeekActionRead]:
    results = []
    for action in actions:
        entries = [entry for entry in logs if str(entry.action_id) == action["id"]]
        results.append(
            WeekActionRead(
                **action,
                actual_minutes=sum(entry.actual_minutes or 0 for entry in entries),
                unknown_entries=sum(entry.actual_minutes is None for entry in entries),
                completed=any(entry.completed for entry in entries),
            )
        )
    return results


async def read_week(
    db: AsyncSession,
    user_id: str,
    week: date,
    revision: int | None = None,
) -> WeekRead:
    window = await calendar.require_start(db, user_id, week)
    current = await db.get(PersonalWeek, (user_id, week))
    if current is None:
        if revision is not None:
            raise LookupError("找不到该周计划版本")
        return WeekRead(week_start=week, week_end=window.week_end, revision=0)
    effective = current.revision if revision is None else revision
    if effective > current.revision:
        raise LookupError("找不到该周计划版本")
    view = WeekRead(
        week_start=week, week_end=window.week_end, revision=effective, time_zone=current.time_zone,
    )
    if revision is None:
        view.draft_goal = current.draft_goal
        view.draft_source_revision = current.draft_source_revision
    snapshot = await _latest_version(db, user_id, week, effective)
    if snapshot is None:
        return view
    entries = await db.scalars(
        select(PersonalWeekLog)
        .where(
            PersonalWeekLog.user_id == user_id,
            PersonalWeekLog.week_start == week,
            PersonalWeekLog.revision <= effective,
        )
        .order_by(PersonalWeekLog.revision)
    )
    versions_by_log = list(entries)
    superseded = {row.supersedes_revision for row in versions_by_log}
    view.logs = [
        _log_view(row) for row in versions_by_log
        if not row.withdrawn and row.revision not in superseded
    ]
    view.actions = _action_view(snapshot.actions, view.logs)
    view.goal = snapshot.goal
    view.capacity_minutes = snapshot.capacity_minutes
    view.day_minutes = snapshot.day_minutes or {}
    if snapshot.source_record_id and snapshot.source_record_revision:
        view.source_record = WeekSource(
            id=snapshot.source_record_id, revision=snapshot.source_record_revision
        )
    view.spent_minutes = sum(entry.actual_minutes or 0 for entry in view.logs)
    view.reserved_minutes = sum(
        max(action.planned_minutes - action.actual_minutes, 0)
        for action in view.actions
        if not action.completed
    )
    view.available_minutes = snapshot.capacity_minutes - view.spent_minutes - view.reserved_minutes
    view.needs_replan = view.available_minutes < 0
    if revision is None:
        versions = await db.scalars(
            select(PersonalWeekVersion)
            .where(
                PersonalWeekVersion.user_id == user_id,
                PersonalWeekVersion.week_start == week,
                PersonalWeekVersion.revision <= effective,
            )
            .order_by(PersonalWeekVersion.revision.desc())
            .limit(30)
        )
        view.history = [
            WeekVersionRead(
                revision=row.revision,
                known_at=row.known_at.replace(tzinfo=UTC),
                capacity_minutes=row.capacity_minutes,
                goal=row.goal,
            )
            for row in versions
        ]
    return view


async def _for_write(
    db: AsyncSession,
    user_id: str,
    week: date,
    revision: int,
) -> PersonalWeek | None:
    await check_write_scope(db, user_id)
    await calendar.require_start(db, user_id, week)
    current = await db.get(PersonalWeek, (user_id, week))
    if (current.revision if current else 0) != revision:
        raise RecordConflict("本周数据已更新，请重新读取后再提交")
    return current


def _new_week(
    db: AsyncSession,
    user_id: str,
    week: date,
    time_zone: str,
) -> PersonalWeek:
    row = PersonalWeek(user_id=user_id, week_start=week, time_zone=time_zone, revision=0)
    db.add(row)
    return row


async def _save_snapshot(
    db: AsyncSession,
    current: PersonalWeek,
    *,
    goal: str,
    minutes: int,
    day_minutes: dict[str, int],
    actions: list[dict],
    source: tuple[str | None, int | None],
) -> None:
    current.revision += 1
    await db.flush()
    db.add(
        PersonalWeekVersion(
            user_id=current.user_id,
            week_start=current.week_start,
            revision=current.revision,
            known_at=datetime.now(UTC),
            goal=goal,
            capacity_minutes=minutes,
            day_minutes=day_minutes,
            actions=actions,
            source_record_id=source[0],
            source_record_revision=source[1],
        )
    )
    await db.flush()


async def set_capacity(db: AsyncSession, owner: str, week: date, data: WeekCapacity) -> WeekRead:
    current = await _for_write(db, owner, week, data.revision)
    if current and current.time_zone != data.time_zone:
        raise RecordConflict("本周已使用固定时区，新一周可另选时区")
    source: tuple[str | None, int | None] = (None, None)
    if data.source_record_id:
        record = await read_record(db, owner, str(data.source_record_id))
        source = (str(record.id), record.revision)
    snapshot = await _latest_version(db, owner, week, current.revision) if current else None
    rules = await calendar.load(db, owner)
    window = rules.require_start(week)
    if data.day_minutes is None:
        day_minutes = (snapshot.day_minutes or {}) if snapshot else {}
    else:
        if any(not week <= day < window.week_end for day in data.day_minutes):
            raise ValueError("每日预算日期须在所选周内")
        day_minutes = {day.isoformat(): value for day, value in data.day_minutes.items()}
    if sum(day_minutes.values()) > data.capacity_minutes:
        raise ValueError("已分配的每日预算总和超过本周可用时间")
    rule = rules.rule_for(week)
    time_zone = data.time_zone if rule == calendar.LEGACY else rule.time_zone
    current = current or _new_week(db, owner, week, time_zone)
    if current.draft_goal == data.goal:
        current.draft_goal = None
        current.draft_source_revision = None
    await _save_snapshot(
        db,
        current,
        goal=data.goal,
        minutes=data.capacity_minutes,
        day_minutes=day_minutes,
        actions=snapshot.actions if snapshot else [],
        source=source,
    )
    return await read_week(db, owner, week)


async def save_plan(db: AsyncSession, owner: str, week: date, data: WeekPlan) -> WeekRead:
    current = await _for_write(db, owner, week, data.revision)
    snapshot = await _latest_version(db, owner, week, data.revision) if current else None
    if current is None or snapshot is None:
        raise RecordConflict("请先保存本周可用时间和目标")
    previous = await read_week(db, owner, week, data.revision)
    existing = {action.id: action for action in previous.actions}
    logged = {entry.action_id for entry in previous.logs}
    supplied = [action.id for action in data.actions if action.id is not None]
    if len(set(supplied)) != len(supplied) or not set(supplied) <= existing.keys():
        raise RecordConflict("行动 ID 不属于当前计划或重复")
    if not logged <= set(supplied):
        raise RecordConflict("请保留已有实际记录的行动")
    actions = []
    for item in data.actions:
        original = existing.get(item.id)
        if (
            original
            and original.completed
            and (item.title != original.title or item.planned_minutes != original.planned_minutes)
        ):
            raise RecordConflict("已完成行动继续保留原计划内容")
        actions.append(
            {
                "id": str(item.id or uuid4()),
                "title": item.title,
                "planned_minutes": item.planned_minutes,
            }
        )
    planned = _action_view(actions, previous.logs)
    reserved = sum(
        max(entry.planned_minutes - entry.actual_minutes, 0)
        for entry in planned
        if not entry.completed
    )
    # B03：普通周计划必须考虑同一窗口内多目标计划的真实投入与剩余预留，
    # 否则会绕过全域资源准入。延迟导入避免 personal_planning ↔ personal_week 循环。
    from app.services import personal_planning as planning

    cross = await planning.cross_entry_usage(db, owner, week)
    excess = (
        previous.spent_minutes
        + reserved
        + cross["spent"]
        + cross["reserved"]
        - snapshot.capacity_minutes
    )
    if excess > 0:
        raise RecordConflict(f"超过本周可用时间 {excess} 分钟，请降低计划预留")
    await _save_snapshot(
        db,
        current,
        goal=snapshot.goal,
        minutes=snapshot.capacity_minutes,
        day_minutes=snapshot.day_minutes or {},
        actions=actions,
        source=(snapshot.source_record_id, snapshot.source_record_revision),
    )
    return await read_week(db, owner, week)


async def log_action(
    db: AsyncSession, owner: str, week: date, data: WeekActual,
    *, supersedes_revision: int | None = None, withdrawn: bool = False,
) -> WeekRead:
    await check_write_scope(db, owner)
    previous = await db.scalar(
        select(PersonalWeekLog).where(
            PersonalWeekLog.user_id == owner,
            PersonalWeekLog.request_key == str(data.request_key),
        )
    )
    if previous:
        fields = ("occurred_on", "actual_minutes", "outcome", "completed")
        if (
            previous.week_start != week
            or previous.action_id != str(data.action_id)
            or previous.supersedes_revision != supersedes_revision
            or previous.withdrawn != withdrawn
            or any(getattr(previous, field) != getattr(data, field) for field in fields)
        ):
            raise RecordConflict("本次保存请求已用于其他行动记录")
        return await read_week(db, owner, week)

    current = await db.get(PersonalWeek, (owner, week))
    if current is None or current.revision != data.revision:
        raise RecordConflict("本周数据已更新，请重新读取后再提交")
    if supersedes_revision is not None:
        view = await read_week(db, owner, week)
        target = next((entry for entry in view.logs if entry.revision == supersedes_revision), None)
        if target is None:
            raise RecordConflict("该条投入已更正或撤回，请重新读取")
        if target.action_id != data.action_id:
            raise ValueError("更正投入必须保留原行动")
    snapshot = await _latest_version(db, owner, week, current.revision)
    if snapshot is None or not any(
        action["id"] == str(data.action_id) for action in snapshot.actions
    ):
        raise LookupError("找不到本周行动")
    if not week <= data.occurred_on < (await calendar.require_start(db, owner, week)).week_end:
        raise ValueError("投入日期须在该周内")
    if data.occurred_on > datetime.now(ZoneInfo(current.time_zone)).date():
        raise ValueError("实际投入日期不能晚于今天")
    current.revision += 1
    db.add(
        PersonalWeekLog(
            user_id=owner,
            week_start=week,
            revision=current.revision,
            request_key=str(data.request_key),
            action_id=str(data.action_id),
            occurred_on=data.occurred_on,
            actual_minutes=data.actual_minutes,
            outcome=data.outcome,
            completed=data.completed,
            supersedes_revision=supersedes_revision,
            withdrawn=withdrawn,
        )
    )
    await db.flush()
    return await read_week(db, owner, week)


async def withdraw_log(
    db: AsyncSession, owner: str, week: date, data: WeekActualWithdrawal, *, entry: int,
) -> WeekRead:
    await check_write_scope(db, owner)
    target = await db.get(PersonalWeekLog, (owner, week, entry))
    if target is None:
        raise LookupError("找不到这条投入")
    return await log_action(db, owner, week, WeekActual(
        revision=data.revision, request_key=data.request_key, action_id=target.action_id,
        occurred_on=target.occurred_on,
    ), supersedes_revision=entry, withdrawn=True)


async def save_adjustment(
    db: AsyncSession,
    owner: str,
    week: date,
    data: WeekAdjustment,
) -> WeekRead:
    current = await _for_write(db, owner, week, data.revision)
    snapshot = await _latest_version(db, owner, week, data.revision) if current else None
    if current is None or snapshot is None:
        raise RecordConflict("请先完成本周计划")
    view = await read_week(db, owner, week, data.revision)
    if not view.logs:
        raise RecordConflict("请先记录本周投入")
    rules = await calendar.load(db, owner)
    following = rules.require_start(week).week_end
    draft = await db.get(PersonalWeek, (owner, following))
    rule = rules.rule_for(following)
    time_zone = current.time_zone if rule == calendar.LEGACY else rule.time_zone
    draft = draft or _new_week(db, owner, following, time_zone)
    if draft.draft_goal == data.goal and draft.draft_source_revision == data.revision:
        return await read_week(db, owner, following)
    draft.revision += 1
    draft.draft_goal = data.goal
    draft.draft_source_revision = data.revision
    await db.flush()
    return await read_week(db, owner, following)


async def export_week_data(db: AsyncSession, user_id: str) -> list[dict]:
    weeks = list(
        await db.scalars(
            select(PersonalWeek.week_start)
            .where(
                PersonalWeek.user_id == user_id,
            )
            .order_by(PersonalWeek.week_start)
        )
    )
    data = []
    for week in weeks:
        current = await read_week(db, user_id, week)
        history = await db.scalars(
            select(PersonalWeekVersion.revision)
            .where(
                PersonalWeekVersion.user_id == user_id,
                PersonalWeekVersion.week_start == week,
                PersonalWeekVersion.revision <= current.revision,
            )
            .order_by(PersonalWeekVersion.revision)
        )
        versions = []
        for revision in history:
            version = await read_week(db, user_id, week, revision)
            versions.append(version.model_dump(mode="json", exclude={"logs", "history"}))
        data.append({"current": current.model_dump(mode="json"), "versions": versions})
    return data


async def purge_weeks(db: AsyncSession, user_id: str) -> None:
    for model in (PersonalWeekLog, PersonalWeekVersion, PersonalWeek, PersonalCalendarRule):
        await db.execute(delete(model).where(model.user_id == user_id))
