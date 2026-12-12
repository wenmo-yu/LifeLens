"""Request and response contracts for explicitly selected model inputs."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.career_documents import Section
from app.schemas.personal_planning import (
    DecisionModelConsent,
    DecisionModelTarget,
    PlanActionInput,
    PlanRevisions,
)
from app.schemas.personal_profile import (
    ClaimKind,
    ClaimPurpose,
    ClaimUse,
    ClaimVersions,
    DatePrecision,
    SubjectKey,
)

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=700)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InterviewSelection(_Strict):
    operation: Literal["interview_followup", "interview_extract"]
    source_id: UUID
    question_ids: list[UUID] = Field(min_length=1, max_length=6)


class ImportSelection(_Strict):
    operation: Literal["import_extract"]
    source_id: UUID
    message_ids: list[UUID] = Field(min_length=1, max_length=8)


class RecordSelection(_Strict):
    operation: Literal["record_extract"]
    source_id: UUID
    revision: int = Field(ge=1, strict=True)


class PlanSelection(_Strict):
    operation: Literal["plan_options"]
    week: date
    goal_ids: list[UUID] = Field(min_length=1, max_length=6)
    plan_id: UUID | None = None
    claim_ids: list[UUID] = Field(default_factory=list, max_length=5)
    claim_versions: ClaimVersions = Field(default_factory=dict)
    decision_ids: list[UUID] = Field(default_factory=list, max_length=5)
    career_entry_ids: list[UUID] = Field(default_factory=list, max_length=5)


class ReviewSelection(_Strict):
    operation: Literal["review_analysis"]
    source_id: UUID


class BriefSelection(_Strict):
    operation: Literal["personal_briefing"]
    week: date
    record_ids: list[UUID] = Field(default_factory=list, max_length=5)
    goal_ids: list[UUID] = Field(default_factory=list, max_length=6)
    claim_ids: list[UUID] = Field(default_factory=list, max_length=5)
    claim_versions: ClaimVersions = Field(default_factory=dict)
    decision_ids: list[UUID] = Field(default_factory=list, max_length=5)
    career_entry_ids: list[UUID] = Field(default_factory=list, max_length=5)
    question: Note | None = None
    history_ids: list[UUID] = Field(default_factory=list, max_length=4)


class RankSelection(_Strict):
    operation: Literal["personal_embedding", "personal_rerank"]
    query: Note
    record_ids: list[UUID] = Field(min_length=2, max_length=5)


class ManualAnalysisSelection(_Strict):
    """V404：有依据的个人说明书，输入仍来自显式选材。"""

    operation: Literal["manual_analysis"]
    week: date
    claim_ids: list[UUID] = Field(default_factory=list, max_length=8)
    claim_versions: ClaimVersions = Field(default_factory=dict)
    record_ids: list[UUID] = Field(default_factory=list, max_length=5)
    goal_ids: list[UUID] = Field(default_factory=list, max_length=8)
    decision_ids: list[UUID] = Field(default_factory=list, max_length=8)
    career_entry_ids: list[UUID] = Field(default_factory=list, max_length=8)


class StagePlanSelection(_Strict):
    """V405：阶段性路线；未来容量未知，只有当前周进入程序校验。"""

    operation: Literal["stage_plan_analysis"]
    week: date
    horizon_weeks: int = Field(default=8, ge=4, le=12)
    goal_ids: list[UUID] = Field(min_length=1, max_length=6)
    claim_ids: list[UUID] = Field(default_factory=list, max_length=8)
    claim_versions: ClaimVersions = Field(default_factory=dict)
    decision_ids: list[UUID] = Field(default_factory=list, max_length=5)
    record_ids: list[UUID] = Field(default_factory=list, max_length=5)


class DecisionAnalysisSelection(_Strict):
    """V406/F403：围绕一条已保存决策的路径比较，周由账户周历确定。"""

    operation: Literal["decision_analysis"]
    week: date
    decision_id: UUID
    claim_ids: list[UUID] = Field(default_factory=list, max_length=8)
    claim_versions: ClaimVersions = Field(default_factory=dict)
    record_ids: list[UUID] = Field(default_factory=list, max_length=5)


ModelSelection = Annotated[
    InterviewSelection | ImportSelection | RecordSelection | PlanSelection | ReviewSelection
    | BriefSelection | RankSelection | ManualAnalysisSelection | StagePlanSelection
    | DecisionAnalysisSelection,
    Field(discriminator="operation"),
]


class ModelConsent(DecisionModelConsent):
    selection: ModelSelection


class ModelPreview(BaseModel):
    fingerprint: str
    target: DecisionModelTarget
    purpose: str
    inputs: dict
    max_response_bytes: int | None = None


class FollowupOutput(_Strict):
    question: str = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=1, max_length=500)


class ReviewOutput(_Strict):
    observations: list[Note] = Field(min_length=1, max_length=5)
    next_steps: list[Note] = Field(max_length=5)


class BriefObservation(_Strict):
    text: Note
    source_ids: list[str] = Field(min_length=1, max_length=5)


class BriefOutput(_Strict):
    observations: list[BriefObservation] = Field(max_length=5)
    next_steps: list[Note] = Field(max_length=5)


class ExtractedItem(_Strict):
    source_id: UUID
    quote: str = Field(min_length=1, max_length=500)
    text: str = Field(min_length=1, max_length=500)
    kind: Literal["preference", "reflection", "event", "goal", "capacity", "career", "decision"]
    uncertainty: str = Field(default="", max_length=300)


class ExtractOutput(_Strict):
    candidates: list[ExtractedItem] = Field(max_length=10)


class SuggestedAction(_Strict):
    title: str = Field(min_length=1, max_length=200)
    goal_id: UUID
    minutes: int = Field(strict=True, ge=1, le=10080)
    expected_outcome: str = Field(default="", max_length=500)
    depends_on: list[str] = Field(default_factory=list, max_length=20)
    due_date: date | None = None


class PlanOption(_Strict):
    title: str = Field(min_length=1, max_length=160)
    assumptions: list[Note] = Field(max_length=4)
    tradeoff: str = Field(min_length=1, max_length=500)
    actions: list[SuggestedAction] = Field(min_length=1, max_length=6)


class PlanOutput(_Strict):
    options: list[PlanOption] = Field(min_length=2, max_length=4)


class ManualInsight(_Strict):
    text: Note
    kind: Literal["observation", "hypothesis", "suggestion"]
    source_ids: list[str] = Field(min_length=1, max_length=6)
    rationale: Note = Field(default="依据不足，待补充", max_length=700)
    uncertainty: Note = Field(default="尚需用户确认", max_length=700)
    suggested_action: Note | None = None


class ManualFact(_Strict):
    """F402：事实由本地业务服务从授权快照构造，不由模型自由生成。"""

    text: Note
    source_id: str
    source_type: Literal["record", "claim", "goal", "decision", "career", "ledger"]
    label: str = Field(default="", max_length=200)


class ManualModelOutput(_Strict):
    """模型只产出洞察与未知项；模型给的 facts 字段一律忽略。"""

    model_config = ConfigDict(extra="ignore")

    insights: list[ManualInsight] = Field(default_factory=list, max_length=5)
    unknowns: list[Note] = Field(default_factory=list, max_length=5)


class ManualAnalysisOutput(ManualModelOutput):
    facts: list[ManualFact] = Field(default_factory=list, max_length=12)


class StageMilestone(_Strict):
    title: Note
    due_week: date | None = None
    outcome: Note = Field(default="", max_length=500)


class StageOption(_Strict):
    title: Note
    focus: Note = Field(default="", max_length=700)
    milestones: list[StageMilestone] = Field(default_factory=list, max_length=6)
    tradeoff: Note = Field(default="", max_length=700)
    assumptions: list[Note] = Field(default_factory=list, max_length=5)
    risks: list[Note] = Field(default_factory=list, max_length=5)
    first_week_actions: list[SuggestedAction] = Field(default_factory=list, max_length=6)
    unknowns: list[Note] = Field(default_factory=list, max_length=5)
    feasibility: Literal["feasible", "infeasible", "needs_input"] | None = None
    conflicts: list[str] = Field(default_factory=list, max_length=20)


class StagePlanOutput(_Strict):
    options: list[StageOption] = Field(min_length=2, max_length=3)
    horizon_weeks: int = Field(default=8, ge=4, le=12)
    week: date | None = None
    revisions: dict = Field(default_factory=dict)
    feasibility: dict = Field(default_factory=dict)
    unknowns: list[Note] = Field(default_factory=list, max_length=5)
    adopted_option: int | None = None
    adopted_title: str | None = None
    adopted_plan_id: str | None = None
    adopted_week: date | None = None
    adopted_at: str | None = None


class DecisionPath(_Strict):
    title: Note
    benefits: str = Field(default="", max_length=700)
    costs: str = Field(default="", max_length=700)
    preconditions: list[Note] = Field(default_factory=list, max_length=5)
    risks: list[Note] = Field(default_factory=list, max_length=5)
    reversibility: str = Field(default="", max_length=500)
    opportunity_cost: str = Field(default="", max_length=500)
    missing_info: list[Note] = Field(default_factory=list, max_length=5)
    next_step: str = Field(default="", max_length=700)


class DecisionAnalysisOutput(_Strict):
    paths: list[DecisionPath] = Field(default_factory=list, max_length=4)
    unknowns: list[Note] = Field(default_factory=list, max_length=5)
    recommendation: Note = Field(default="", max_length=700)


class EvaluatedOption(PlanOption):
    feasibility: Literal["feasible", "infeasible", "needs_input"]
    conflicts: list[Note] = Field(max_length=20)
    total_minutes: int = Field(ge=1, le=504000)


class PlanReceipt(_Strict):
    week: date
    revisions: PlanRevisions
    options: list[EvaluatedOption] = Field(min_length=2, max_length=4)
    pinned_actions: list[PlanActionInput] = Field(max_length=50)


class PlanAdoption(_Strict):
    result: PlanReceipt
    option: int = Field(ge=0, le=3)


class ReviewAdoption(_Strict):
    result: ReviewOutput


class ManualAnalysisAdoption(_Strict):
    result: ManualAnalysisOutput


class StagePlanAdoption(_Strict):
    result: StagePlanOutput
    option: int = Field(ge=0, le=2)


class DecisionAnalysisAdoption(_Strict):
    result: DecisionAnalysisOutput


class ExtractClaimEdit(ClaimUse):
    subject_key: SubjectKey | None = None
    kind: ClaimKind | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    date_precision: DatePrecision = "unknown"
    privacy_scope: Literal["personal", "sensitive"] = "sensitive"
    allowed_purposes: list[ClaimPurpose] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def coherent_dates(self):
        if self.valid_from and self.valid_to and self.valid_from >= self.valid_to:
            raise ValueError("失效日期必须晚于生效日期")
        bounds = [bound for bound in (self.valid_from, self.valid_to) if bound is not None]
        if bounds and self.date_precision == "unknown":
            raise ValueError("填写日期后请选择日期精度")
        if self.date_precision == "month" and any(bound.day != 1 for bound in bounds):
            raise ValueError("按月记录时使用当月第一天")
        if self.date_precision == "year" and any(
            (bound.month, bound.day) != (1, 1) for bound in bounds
        ):
            raise ValueError("按年记录时使用当年第一天")
        return self


class ExtractEdit(_Strict):
    index: int = Field(ge=0, le=9)
    text: str = Field(min_length=1, max_length=500)
    claim: ExtractClaimEdit | None = None
    event_date: date | None = None
    decision_options: list[Note] = Field(default_factory=list, max_length=10)
    career_section: Section | None = None
    career_title: str | None = Field(default=None, max_length=160)
    week: date | None = None
    capacity_minutes: int | None = Field(default=None, ge=0, le=10080, strict=True)
    week_goal: str | None = Field(default=None, max_length=500)
    time_zone: str | None = Field(default=None, max_length=128)


class ExtractAdoption(_Strict):
    result: ExtractOutput
    selected: list[ExtractEdit] = Field(min_length=1, max_length=10)


class AdoptedCandidate(BaseModel):
    index: int
    id: str
    kind: str
    approval_status: Literal["confirmed"]
