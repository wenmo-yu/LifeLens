"""S4 周期复盘、产物与选择性迁移的 API 结构。"""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.personal_profile import ClaimVersions

PeriodType = Literal["week", "month", "year"]
ArtifactType = Literal[
    "review_report", "personal_manual", "life_plan", "decision_memo", "context_pack",
    "ai_personal_manual", "stage_plan", "decision_analysis",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReviewInput(_Strict):
    request_key: UUID
    period_type: PeriodType
    period_start: date
    findings: str = Field(default="", max_length=6000)
    next_adjustment: str = Field(default="", max_length=2000)
    status: Literal["draft", "confirmed"] = "draft"


class ReviewScheduleInput(_Strict):
    period_type: PeriodType
    period_start: date
    status: Literal["active", "paused"] = "active"


class ReviewScheduleRead(BaseModel):
    id: str
    period_type: str
    period_start: date
    status: str
    model_authorized_until: datetime | None = None
    latest_model_status: str | None = None


class ReviewRevision(_Strict):
    request_key: UUID
    findings: str = Field(max_length=6000)
    next_adjustment: str = Field(default="", max_length=2000)
    status: Literal["draft", "confirmed"] = "confirmed"


class ReviewRead(BaseModel):
    id: str
    revision: int
    period_type: str
    period_start: date
    period_end: date
    time_zone: str
    input_snapshot: dict
    summary: dict
    findings: str
    next_adjustment: str
    status: str
    created_at: datetime


class ContextSelection(_Strict):
    claim_ids: list[str] = Field(default_factory=list, max_length=50)
    claim_versions: ClaimVersions = Field(default_factory=dict)
    goal_ids: list[str] = Field(default_factory=list, max_length=50)
    decision_ids: list[str] = Field(default_factory=list, max_length=50)
    review_id: str | None = None


class ArtifactGenerate(_Strict):
    request_key: UUID
    artifact_type: ArtifactType
    title: str = Field(min_length=1, max_length=300)
    review_id: str | None = None
    privacy_scope: Literal["personal", "sensitive"] = "personal"
    context_selection: ContextSelection | None = None
    preview_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class ArtifactEdit(_Strict):
    content: dict[str, object] = Field(min_length=1)
    title: str | None = Field(default=None, min_length=1, max_length=300)


class ArtifactRead(BaseModel):
    id: str
    artifact_type: str
    title: str
    version: int
    content: dict
    input_manifest: dict
    source_refs: list[str]
    privacy_scope: str
    status: str
    created_at: datetime


class MigrationInput(_Strict):
    request_key: UUID
    schema_version: str = Field(min_length=1, max_length=32)
    payload: dict[str, object]


class MigrationRead(BaseModel):
    id: str
    status: str
    source_schema_version: str
    source_hash: str
    summary: dict
    mapping: dict
    created_at: datetime
