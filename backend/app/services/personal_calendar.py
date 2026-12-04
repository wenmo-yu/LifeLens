"""Effective-dated week boundaries shared by planning, reviews and Agent tools."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_calendar import PersonalCalendarRule
from app.models.personal_planning import PersonalPlan, PersonalPlanLedger
from app.models.personal_reflection import PersonalReview
from app.models.personal_week import PersonalWeek
from app.runtime.store import check_write_scope
from app.schemas.personal_week import CalendarInput, CalendarRead, CalendarWindow

DEFAULT_ZONE = "Asia/Shanghai"
DAY = timedelta(days=1)
WEEK = timedelta(days=7)


class InvalidWeek(ValueError):
    pass


@dataclass(frozen=True)
class Rule:
    effective_from: date
    first_weekday: int
    time_zone: str


LEGACY = Rule(date.min, 0, DEFAULT_ZONE)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Calendar:
    rules: tuple[Rule, ...]

    def rule_for(self, day: date) -> Rule:
        return next(rule for rule in reversed(self.rules) if rule.effective_from <= day)

    def window(self, day: date) -> CalendarWindow:
        if day < date.min + WEEK or day > date.max - 2 * WEEK:
            raise InvalidWeek("日期超出周历范围")
        rule = self.rule_for(day)
        start = day - timedelta(days=(day.weekday() - rule.first_weekday) % 7)
        following = next((r.effective_from for r in self.rules if r.effective_from > day), None)
        end = start + WEEK
        return CalendarWindow(
            week_start=start, week_end=min(end, following) if following else end,
            time_zone=rule.time_zone,
        )

    def require_start(self, day: date) -> CalendarWindow:
        window = self.window(day)
        if window.week_start != day:
            raise InvalidWeek(f"请选择该周开始日期 {window.week_start.isoformat()}")
        return window

    def today(self, instant: datetime) -> date:
        for index in range(len(self.rules) - 1, 0, -1):
            rule = self.rules[index]
            previous = self.rules[index - 1]
            # Wait for midnight in both zones so the old date label cannot recur.
            activation = max(
                datetime.combine(rule.effective_from, time.min, ZoneInfo(zone))
                for zone in (rule.time_zone, previous.time_zone)
            )
            if instant >= activation:
                return instant.astimezone(ZoneInfo(rule.time_zone)).date()
            previous_today = instant.astimezone(ZoneInfo(previous.time_zone)).date()
            if previous_today >= rule.effective_from:
                return rule.effective_from - DAY
        return instant.astimezone(ZoneInfo(DEFAULT_ZONE)).date()

    def intersecting(self, start: date, end: date) -> list[date]:
        result = []
        week = self.window(start)
        while week.week_start <= end:
            result.append(week.week_start)
            if week.week_end > end:
                break
            week = self.window(week.week_end)
        return result


async def load(db: AsyncSession, owner: str) -> Calendar:
    rows = await db.scalars(
        select(PersonalCalendarRule)
        .where(PersonalCalendarRule.user_id == owner)
        .order_by(PersonalCalendarRule.effective_from)
    )
    return Calendar((LEGACY, *(Rule(r.effective_from, r.first_weekday, r.time_zone) for r in rows)))


async def require_start(db: AsyncSession, owner: str, week: date) -> CalendarWindow:
    return (await load(db, owner)).require_start(week)


async def settings(db: AsyncSession, owner: str, day: date | None = None) -> CalendarRead:
    calendar = await load(db, owner)
    today = calendar.today(_now())
    selected = calendar.window(day or today)
    saved_week = await db.get(PersonalWeek, (owner, selected.week_start))
    if saved_week is not None:
        selected.time_zone = saved_week.time_zone
    current = calendar.rule_for(today)
    upcoming = [rule for rule in calendar.rules if rule.effective_from > today]
    latest = calendar.rules[-1]
    return CalendarRead(
        today=today, window=selected,
        first_weekday=current.first_weekday, time_zone=current.time_zone,
        pending_from=upcoming[0].effective_from if upcoming else None,
        saved_first_weekday=latest.first_weekday, saved_time_zone=latest.time_zone,
    )


async def save(db: AsyncSession, owner: str, data: CalendarInput) -> CalendarRead:
    await check_write_scope(db, owner)
    calendar = await load(db, owner)
    latest = calendar.rules[-1]
    if (latest.first_weekday, latest.time_zone) == (data.first_weekday, data.time_zone):
        return await settings(db, owner)
    now = _now()
    today = calendar.today(now)
    boundary = calendar.window(max(today, latest.effective_from)).week_end
    # Persisted windows remain valid, even when created for a future date.
    for model in (PersonalWeek, PersonalPlan, PersonalPlanLedger):
        last = await db.scalar(select(func.max(model.week_start)).where(model.user_id == owner))
        if last is not None:
            boundary = max(boundary, calendar.require_start(last).week_end)
    last_review = await db.scalar(select(func.max(PersonalReview.period_end)).where(
        PersonalReview.user_id == owner, PersonalReview.period_type == "week",
    ))
    if last_review is not None:
        boundary = max(boundary, last_review + DAY)
    effective = boundary + timedelta(days=(data.first_weekday - boundary.weekday()) % 7)
    calendar.window(effective)  # Refuse dates beyond the supported range.
    db.add(PersonalCalendarRule(
        user_id=owner, effective_from=effective,
        first_weekday=data.first_weekday, time_zone=data.time_zone,
    ))
    await db.flush()
    return await settings(db, owner)


async def export_rules(db: AsyncSession, owner: str) -> list[dict]:
    calendar = await load(db, owner)
    return [
        {"effective_from": rule.effective_from.isoformat(), "first_weekday": rule.first_weekday,
         "time_zone": rule.time_zone}
        for rule in calendar.rules[1:]
    ]
