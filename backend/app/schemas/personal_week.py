from datetime import date, datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

Minutes = Annotated[int, Field(ge=0, le=10_080, strict=True)]
GoalText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


def _validate_zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("请选择有效的工作区时区") from exc
    return value


WeekZone = Annotated[str, Field(min_length=1, max_length=128), AfterValidator(_validate_zone)]


class WeekCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=0, strict=True)


class CalendarInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_weekday: int = Field(ge=0, le=6, strict=True)
    time_zone: WeekZone


class CalendarWindow(BaseModel):
    week_start: date
    week_end: date  # Exclusive
    time_zone: str


class CalendarRead(BaseModel):
    today: date
    window: CalendarWindow
    first_weekday: int
    time_zone: str
    pending_from: date | None
    saved_first_weekday: int
    saved_time_zone: str


class WeekCapacity(WeekCommand):
    time_zone: WeekZone
    capacity_minutes: Minutes
    goal: GoalText
    source_record_id: UUID | None = None
    day_minutes: dict[date, Annotated[int, Field(ge=0, le=1440, strict=True)]] | None = Field(
        default=None, max_length=7,
    )


class WeekPlannedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID | None = None
    title: GoalText
    planned_minutes: Minutes


class WeekPlan(WeekCommand):
    actions: list[WeekPlannedAction] = Field(max_length=50)


class WeekActual(WeekCommand):
    request_key: UUID
    action_id: UUID
    occurred_on: date
    actual_minutes: Minutes | None = None
    outcome: str = Field(default="", max_length=2000)
    completed: bool = Field(default=False, strict=True)


class WeekActualWithdrawal(WeekCommand):
    request_key: UUID


class WeekAdjustment(WeekCommand):
    goal: GoalText


class WeekSource(BaseModel):
    id: UUID
    revision: int


class WeekLogRead(BaseModel):
    revision: int
    action_id: UUID
    occurred_on: date
    actual_minutes: int | None
    outcome: str
    completed: bool


class WeekActionRead(BaseModel):
    id: UUID
    title: str
    planned_minutes: int
    actual_minutes: int
    unknown_entries: int
    completed: bool


class WeekVersionRead(BaseModel):
    revision: int
    known_at: datetime
    capacity_minutes: int
    goal: str


class WeekRead(BaseModel):
    week_start: date
    week_end: date
    revision: int
    time_zone: str | None = None
    capacity_minutes: int | None = None
    day_minutes: dict[str, int] = Field(default_factory=dict)
    goal: str | None = None
    source_record: WeekSource | None = None
    actions: list[WeekActionRead] = Field(default_factory=list)
    logs: list[WeekLogRead] = Field(default_factory=list)
    history: list[WeekVersionRead] = Field(default_factory=list)
    spent_minutes: int = 0
    reserved_minutes: int = 0
    available_minutes: int | None = None
    needs_replan: bool = False
    draft_goal: str | None = None
    draft_source_revision: int | None = None
