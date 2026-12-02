"""S2 时序陈述与个人说明书的 API 结构。"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ClaimKind = Literal[
    "fact", "self_report", "preference", "reflection", "hypothesis", "intention"
]
DatePrecision = Literal["day", "month", "year", "unknown"]
PrivacyScope = Literal["personal", "sensitive"]


class ClaimDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_key: str = Field(min_length=3, max_length=120,
                             pattern=r"^[a-z][a-z0-9_.+-]*$")
    kind: ClaimKind
    value: dict[str, object] = Field(default_factory=dict)
    valid_from: date | None = None
    valid_to: date | None = None
    date_precision: DatePrecision = "day"
    privacy_scope: PrivacyScope = "personal"
    source_refs: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("source_refs")
    @classmethod
    def unique_refs(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("来源引用不能重复")
        return values

    @field_validator("value")
    @classmethod
    def text_or_structured(cls, value: dict[str, object]) -> dict[str, object]:
        if not value:
            raise ValueError("陈述内容不能为空")
        return value


class ClaimRead(BaseModel):
    id: str
    revision: int
    subject_key: str
    kind: ClaimKind
    value: dict[str, object]
    valid_from: date | None
    valid_to: date | None
    date_precision: DatePrecision
    known_from: datetime
    known_to: datetime | None
    recorded_at: datetime
    approval_status: Literal["proposed", "confirmed", "rejected", "superseded", "withdrawn"]
    source_refs: list[str]
    supersedes_id: str | None
    privacy_scope: PrivacyScope
    excerpt: str


class ClaimDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    decision: Literal["confirm", "reject"]


class ClaimQuery(BaseModel):
    valid_at: date | None = None
    known_at: datetime | None = None


class SpecRead(BaseModel):
    generated_at: datetime
    confirmed: list[ClaimRead]
    unknown_start: list[ClaimRead]
    source_count: int


class ContextRead(BaseModel):
    purpose: str
    valid_at: date
    known_at: datetime
    policy_version: str
    claims: list[ClaimRead]
    excluded_count: int
    budget_chars: int | None = None
    cursor: str | None = None
    truncated: bool = False
    manifest: dict[str, object]
