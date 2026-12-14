"""S2 时序陈述与个人说明书的 API 结构。"""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

ClaimKind = Literal[
    "fact", "self_report", "preference", "reflection", "hypothesis", "intention"
]
DatePrecision = Literal["day", "month", "year", "unknown"]
PrivacyScope = Literal["personal", "sensitive"]
ClaimPurpose = Literal["self", "planning", "export"]
ClaimVersions = Annotated[dict[str, Annotated[int, Field(ge=1, strict=True)]], Field(max_length=50)]
SubjectKey = Annotated[
    str, StringConstraints(min_length=3, max_length=120, pattern=r"^[a-z][a-z0-9_.+-]*$"),
]


class ClaimUse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    privacy_scope: PrivacyScope = "personal"
    allowed_purposes: list[ClaimPurpose] | None = Field(default=None, max_length=3)

    @model_validator(mode="after")
    def coherent_purposes(self):
        if self.allowed_purposes is not None:
            purposes = set(self.allowed_purposes)
            if len(purposes) != len(self.allowed_purposes):
                raise ValueError("陈述用途不能重复")
            if self.privacy_scope == "sensitive" and purposes - {"self"}:
                raise ValueError("私密陈述只可选择用于个人助手")
        return self


class ClaimDraft(ClaimUse):
    subject_key: SubjectKey
    kind: ClaimKind
    value: dict[str, object] = Field(default_factory=dict)
    valid_from: date | None = None
    valid_to: date | None = None
    date_precision: DatePrecision = "day"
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
    entity_revision: int
    version_revision: int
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
    allowed_purposes: list[ClaimPurpose] | None = None
    excerpt: str
    # Server-assigned provenance of this exact fragment (manual_independent /
    # source_attested / model_derived / adopted_derived / legacy_unknown).
    provenance: str | None = None


class ClaimDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    entity_revision: int | None = Field(default=None, ge=1)
    decision: Literal["confirm", "reject"]


class ClaimUseUpdate(BaseModel):
    """B308/B406: patch use fields with explicit field-presence semantics.

    ``revision`` is the legacy entity CAS field accepted from older clients;
    new clients should send ``entity_revision``. Omitted fields keep their
    current values, while an explicit empty list means "no purpose allowed".
    An explicit null restores the default-purpose policy and is a deliberate
    choice, never the result of omitting the field.
    """

    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    entity_revision: int | None = Field(default=None, ge=1)
    privacy_scope: PrivacyScope | None = None
    allowed_purposes: list[ClaimPurpose] | None = Field(default=None, max_length=3)

    @model_validator(mode="after")
    def coherent_purposes(self):
        if "privacy_scope" in self.model_fields_set and self.privacy_scope is None:
            raise ValueError("隐私范围不能设为 null；请显式选择 personal 或 sensitive")
        if "allowed_purposes" in self.model_fields_set and self.allowed_purposes is not None:
            purposes = set(self.allowed_purposes)
            if len(purposes) != len(self.allowed_purposes):
                raise ValueError("陈述用途不能重复")
            if self.privacy_scope == "sensitive" and purposes - {"self"}:
                raise ValueError("私密陈述只可选择用于个人助手")
        return self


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
