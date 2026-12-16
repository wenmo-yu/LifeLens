"""M1 unified cognition kernel API schemas (strict, no extra fields)."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.agent import PersonalSourceSelection
from app.schemas.personal_planning import PlanActionInput, PlanRevisions

Category = Literal[
    "fact", "self_report", "preference", "reflection", "hypothesis",
    "intention", "experience", "goal", "decision",
]
Modality = Literal[
    "assertion", "negation", "intention", "wish", "conditional",
    "hypothesis", "quotation", "unknown",
]
SourceKind = Literal[
    "chat_message", "import_item", "record", "interview_answer", "review_feedback"
]
Subject = Literal["self", "other", "unknown"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceRefIn(StrictModel):
    kind: SourceKind
    source_id: str = Field(min_length=1, max_length=192)
    source_version: str = Field(min_length=1, max_length=64)
    span_start: int = Field(ge=0)
    span_end: int = Field(ge=1)
    span_hash: str = Field(min_length=64, max_length=64)
    subject: Subject = "self"
    identity_revision: int | None = None
    role: Literal["support", "counter", "context"] = "support"
    # Requested metadata used for the candidate version; server re-verifies the
    # exact evidence text and identity before persisting.
    category: Category | None = None
    modality: Modality | None = None
    scene_scope: str | None = Field(default=None, max_length=120)
    date_precision: Literal["day", "month", "year", "unknown"] = "unknown"
    applicability: Literal["current", "bounded", "past_only", "unknown"] = "unknown"
    valid_from: date | None = None
    valid_to: date | None = None
    limitation: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def span_order(self):
        if self.span_end <= self.span_start:
            raise ValueError("引用区间顺序错误")
        if self.valid_from and self.valid_to and self.valid_from >= self.valid_to:
            raise ValueError("有效区间顺序错误")
        return self


class ManualFindingIn(StrictModel):
    request_key: str = Field(min_length=1, max_length=36)
    refs: list[SourceRefIn] = Field(min_length=1, max_length=50)
    statement: str = Field(min_length=1, max_length=2000)
    category: Category = "self_report"
    modality: Modality = "assertion"
    quality_state: Literal["manual", "experimental", "validated"] = "manual"

    @field_validator("refs")
    @classmethod
    def unique_refs(cls, values: list[SourceRefIn]) -> list[SourceRefIn]:
        keys = [(item.source_id, item.span_start, item.span_end) for item in values]
        if len(set(keys)) != len(keys):
            raise ValueError("证据引用不能重复")
        return values


class FindingRead(BaseModel):
    id: str
    revision: int
    status: str
    statement: str
    category: str
    modality: str
    quality_state: str
    applicability: str | None = None
    scene_scope: str | None = None
    statement_hash: str
    evidence_revision: int
    claim_id: str | None = None
    citations: list[dict] = Field(default_factory=list)


class FindingDecisionIn(StrictModel):
    request_key: str = Field(min_length=1, max_length=36)
    expected_finding_revision: int = Field(ge=1)
    expected_statement_hash: str | None = Field(default=None, max_length=64)
    expected_evidence_revision: int | None = Field(default=None, ge=1)
    expected_claim_entity_revision: int | None = Field(default=None, ge=1)
    decision: Literal["confirm", "reject", "withdraw", "reopen"]
    approved_statement: str | None = Field(default=None, max_length=2000)
    category: Category | None = None
    modality: Modality | None = None
    applicability: Literal["current", "bounded", "past_only", "unknown"] = "unknown"
    valid_from: date | None = None
    valid_to: date | None = None
    date_precision: Literal["day", "month", "year", "unknown"] = "unknown"
    scene_scope: str | None = Field(default=None, max_length=120)
    purposes: list[Literal["self", "planning", "export"]] = Field(
        default_factory=list, max_length=3
    )
    privacy_scope: Literal["personal", "sensitive"] = "personal"
    edit_mode: Literal["same_meaning", "independent_self_report"] = "same_meaning"

    @model_validator(mode="after")
    def coherent(self):
        if self.valid_from and self.valid_to and self.valid_from >= self.valid_to:
            raise ValueError("有效区间顺序错误")
        if self.privacy_scope == "sensitive" and any(p != "self" for p in self.purposes):
            raise ValueError("私密认知只可用于个人助手")
        return self


class DecisionRead(BaseModel):
    finding_id: str
    revision: int
    status: str
    claim_id: str | None = None
    claim_version: int | None = None
    replayed: bool = False


class CapabilityRead(BaseModel):
    level: Literal["L0", "L1", "L2", "L3"]
    available: bool
    reason_code: str | None = None


AnalysisMode = Literal["quick", "incremental", "full"]


class JobPreviewIn(StrictModel):
    refs: list[SourceRefIn] = Field(min_length=1, max_length=120)
    level: Literal["L0", "L1", "L2"] = "L1"
    purpose: Literal["self", "planning"] = "self"
    mode: AnalysisMode = "incremental"
    budget: int = Field(default=4000, ge=500, le=100000)


class PreviewSegment(BaseModel):
    """One frozen unit as the user reviews it before authorising (D1)."""

    coverage_key: str | None = None
    group_key: str | None = None
    status: str
    reason: str | None = None
    # The exact masked text the model will see, so the user reviews content,
    # not a hash or a count.
    shown: list[dict] = Field(default_factory=list)
    evidence_digest: str | None = None
    outbound_digest: str | None = None
    payload_digest: str | None = None
    input_upper_bound: int = 0
    output_upper_bound: int = 0
    reserve_upper_bound: int = 0


class JobPreviewRead(BaseModel):
    fingerprint: str
    level: str
    purpose: str
    target_count: int
    segment_count: int
    budget: int
    pipeline_version: str
    model_fingerprint: str
    mode: AnalysisMode = "incremental"
    eligible: list[str] = Field(default_factory=list)
    selected: list[str] = Field(default_factory=list)
    omitted: list[dict] = Field(default_factory=list)
    excluded: list[str] = Field(default_factory=list)
    # D1: everything the user needs to understand and authorise the exact send.
    recipient: str | None = None
    operation: str = "extract"
    expires_in_seconds: int = 0
    reserve_upper_bound: int = 0
    segments: list[PreviewSegment] = Field(default_factory=list)


class JobAuthorizeIn(StrictModel):
    request_key: str = Field(min_length=1, max_length=36)
    fingerprint: str = Field(min_length=64, max_length=64)
    refs: list[SourceRefIn] = Field(min_length=1, max_length=120)
    level: Literal["L0", "L1", "L2"] = "L1"
    purpose: Literal["self", "planning"] = "self"
    mode: AnalysisMode = "incremental"
    budget: int = Field(default=4000, ge=500, le=100000)
    confirmed: bool = True

    @model_validator(mode="after")
    def must_confirm(self):
        if not self.confirmed:
            raise ValueError("必须明确确认授权")
        return self


class JobRead(BaseModel):
    id: str
    fingerprint: str
    level: str
    execution_state: str
    review_state: str
    billing_state: str
    budget: int
    recipient: str | None = None
    created_at: str


class JobControlIn(StrictModel):
    action: Literal["pause", "resume", "cancel", "retry", "reauthorize"]


class JobReauthorizeIn(StrictModel):
    request_key: str = Field(min_length=1, max_length=36)
    fingerprint: str = Field(min_length=64, max_length=64)
    # L3 synthesis re-authorisation re-builds refs from its frozen topic
    # manifest, so the caller need not resend extraction refs.
    refs: list[SourceRefIn] = Field(default_factory=list, max_length=120)
    level: Literal["L0", "L1", "L2", "L3"] = "L1"
    purpose: Literal["self", "planning"] = "self"
    mode: Literal["quick", "incremental", "full", "synthesis"] = "incremental"
    budget: int = Field(default=4000, ge=500, le=100000)


class TopicRenameIn(StrictModel):
    label: str = Field(min_length=1, max_length=200)
    expected_revision: int = Field(ge=1)


class TopicMergeIn(StrictModel):
    source_topic_id: str = Field(min_length=1, max_length=36)
    target_topic_id: str = Field(min_length=1, max_length=36)
    expected_source_revision: int = Field(ge=1)
    expected_target_revision: int = Field(ge=1)


class TopicSplitIn(StrictModel):
    finding_ids: list[str] = Field(min_length=1, max_length=50)
    label: str = Field(min_length=1, max_length=200)
    expected_revision: int = Field(ge=1)


class SynthesisIn(StrictModel):
    topic_id: str = Field(min_length=1, max_length=120)
    level: Literal["local", "L3"] = "local"
    # L3 requires the fingerprint echoed from POST /synthesis/prepare; the
    # user must explicitly authorise the exact bounded payload and recipient.
    fingerprint: str | None = None
    request_key: UUID | None = None


class ActionDraftIn(StrictModel):
    """User-edited advice adopted as a plan draft, never auto-activated."""

    request_key: UUID
    selection: PersonalSourceSelection
    manifest_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    week_start: date
    goal_ids: list[str] = Field(default_factory=list, max_length=20)
    actions: list[PlanActionInput] = Field(default_factory=list, max_length=50)
    revisions: PlanRevisions
    # Optional trusted generation receipt from the model task that produced the
    # advice. Distinct from ``selection`` (what the user authorised to read):
    # this records what the model actually based the adopted suggestion on and
    # which suggestion revision the user accepted.
    generation_receipt: dict | None = None


class ActionDraftActivateIn(StrictModel):
    plan_id: str = Field(min_length=1, max_length=64)
    revision: int = Field(ge=1)
    revisions: PlanRevisions
    replaces: list[str] = Field(default_factory=list, max_length=50)


class ReviewFeedbackIn(StrictModel):
    """User judgment on a review observation; not a fact until confirmed."""

    request_key: UUID
    review_id: str = Field(min_length=1, max_length=64)
    target_key: str = Field(min_length=1, max_length=120)
    verdict: Literal["useful", "not_applicable"]
    reason: str = Field(min_length=1, max_length=2000)
    create_candidate: bool = True


class ReviewFeedbackRevision(StrictModel):
    """K26 correction of one feedback source as a new immutable revision."""

    request_key: UUID
    verdict: Literal["useful", "not_applicable"]
    reason: str = Field(min_length=1, max_length=2000)
    create_candidate: bool = True


class IndependentGoalIn(StrictModel):
    """A new manual declaration after the original cognition lost its evidence."""

    request_key: UUID
    original_goal_id: str = Field(min_length=1, max_length=64)
    statement: str = Field(min_length=1, max_length=500)


class JobUnitRead(BaseModel):
    id: str
    position: int
    status: str
    attempt_no: int
    coverage_key: str
    target_count: int


class JobLedgerRead(BaseModel):
    budget: int
    attempts: int
    reserved: int
    actual_in: int
    actual_out: int
    spent: int
