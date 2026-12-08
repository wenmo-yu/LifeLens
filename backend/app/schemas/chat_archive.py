from datetime import date
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)


def valid_zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("请选择有效的时区") from exc
    return value


Zone = Annotated[str, StringConstraints(min_length=1, max_length=128), AfterValidator(valid_zone)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatWindow(StrictModel):
    since: date | None = None
    until: date | None = None
    include_undated: bool = False

    @model_validator(mode="after")
    def check_window(self):
        if self.since and self.until and self.since > self.until:
            raise ValueError("开始日期不能晚于结束日期")
        for boundary in (self.since, self.until):
            if boundary and not 1900 <= boundary.year <= 9998:
                raise ValueError("请选择 1900 到 9998 年之间的日期")
        return self


class ArchiveSelection(ChatWindow):
    scan_id: UUID
    sessions: list[str] = Field(min_length=1, max_length=1000)
    selves: dict[str, Annotated[str, StringConstraints(min_length=1, max_length=200)]] = Field(
        default_factory=dict,
        max_length=1000,
    )
    kinds: list[str] = Field(default_factory=list, max_length=20)
    include_groups: bool = False


class ArchiveConfirm(StrictModel):
    selection: ArchiveSelection
    fingerprint: str = Field(min_length=64, max_length=64)
    request_key: UUID


class ImportSelection(StrictModel):
    sessions: list[str] = Field(min_length=1, max_length=1000)
    selves: dict[str, Annotated[str, StringConstraints(min_length=1, max_length=200)]] = Field(
        default_factory=dict, max_length=1000
    )
    kinds: list[str] = Field(default_factory=list, max_length=20)
    include_groups: bool = False
    since: date | None = None
    until: date | None = None
    include_undated: bool = True


class ImportCommit(StrictModel):
    fingerprint: str = Field(min_length=8, max_length=64)
    request_key: UUID


class IdentityConfirm(StrictModel):
    raw_sender: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    confirmed_as: Literal["self", "other", "unknown"]
    reason: Annotated[str, StringConstraints(max_length=200)] = "用户确认"


class AnalysisSelection(ChatWindow):
    session_id: UUID
    time_zone: Zone
    budget: int = Field(ge=2_000, le=5_000_000)


class AnalysisJobSelection(ChatWindow):
    session_ids: list[UUID] = Field(min_length=1, max_length=20)
    time_zone: Zone
    budget: int = Field(ge=2_000, le=5_000_000)
    mode: Literal["quick", "incremental", "full"] = "quick"
    strategy: Literal["time", "balanced"] = "time"


class AnalysisJobConfirm(StrictModel):
    selection: AnalysisJobSelection
    fingerprint: str = Field(min_length=64, max_length=64)
    request_key: UUID
    confirmed: Literal[True]


class AnalysisConfirm(StrictModel):
    selection: AnalysisSelection
    fingerprint: str = Field(min_length=64, max_length=64)
    request_key: UUID
    confirmed: Literal[True]


class InsightDecision(StrictModel):
    revision: int = Field(ge=1)
    status: Literal["confirmed", "rejected", "withdrawn", "reopen"]
    statement: str | None = Field(default=None, max_length=700)
    purposes: list[Literal["self", "planning", "export"]] = Field(
        default_factory=list, max_length=3
    )
    evidence_revision: int | None = Field(default=None, ge=1)
    statement_hash: str | None = Field(default=None, max_length=64)
    applicability: Literal["past_only", "current", "bounded", "scene_specific", "unknown"] = (
        "unknown"
    )
    valid_from: date | None = None
    valid_to: date | None = None


class InsightProjection(StrictModel):
    revision: int = Field(ge=1)
    kind: Literal["goal", "career"]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    target_date: date | None = None
