"""S3 目标、决策与共享资源账本的 API 结构。"""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

GoalStatus = Literal["draft", "active", "paused", "completed", "cancelled"]
PlanStatus = Literal["draft", "active", "paused", "superseded", "cancelled"]
Feasibility = Literal["feasible", "infeasible", "needs_input"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GoalInput(_Strict):
    request_key: UUID
    title: str = Field(min_length=1, max_length=500)
    domain: str = Field(min_length=1, max_length=64)
    priority: int = Field(ge=1, le=5)
    success_criteria: str = Field(default="", max_length=2000)
    target_date: date | None = None
    status: GoalStatus = "draft"


MilestoneLabel = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160),
]
MilestoneOutcome = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class GoalMilestone(_Strict):
    id: UUID
    stage: MilestoneLabel
    title: MilestoneLabel
    due_date: date | None = None
    expected_outcome: MilestoneOutcome = Field(min_length=1)
    actual_outcome: MilestoneOutcome = ""


class GoalUpdate(_Strict):
    revision: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=500)
    domain: str | None = Field(default=None, min_length=1, max_length=64)
    priority: int | None = Field(default=None, ge=1, le=5)
    success_criteria: str | None = Field(default=None, max_length=2000)
    target_date: date | None = None
    status: GoalStatus | None = None
    milestones: list[GoalMilestone] | None = Field(default=None, max_length=24)


class GoalRead(BaseModel):
    id: str
    revision: int
    title: str
    domain: str
    priority: int
    success_criteria: str
    target_date: date | None
    status: str
    created_at: datetime
    milestones: list[GoalMilestone] = Field(default_factory=list)


class DecisionInput(_Strict):
    request_key: UUID
    question: str = Field(min_length=1, max_length=1000)
    options: list[str] = Field(min_length=2, max_length=10)
    criteria: list[str] = Field(default_factory=list, max_length=20)
    assumptions: str = Field(default="", max_length=2000)

    @field_validator("options")
    @classmethod
    def unique_options(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("候选项不能重复")
        return values


class DecisionChoice(_Strict):
    revision: int = Field(ge=1)
    selected_option: str = Field(min_length=1, max_length=500)
    rationale: str = Field(default="", max_length=2000)


class DecisionFollowupInput(_Strict):
    request_key: UUID
    revision: int = Field(ge=1)
    observed_on: date
    outcome: str = Field(min_length=1, max_length=2000)
    learning: str = Field(default="", max_length=2000)


class DecisionFollowupRead(BaseModel):
    request_key: UUID
    choice: str
    observed_on: date
    outcome: str
    learning: str


class DecisionRead(BaseModel):
    id: str
    revision: int
    question: str
    options: list[str]
    criteria: list[str]
    assumptions: str
    selected_option: str | None
    rationale: str
    decided_at: datetime | None
    created_at: datetime
    followups: list[DecisionFollowupRead] = Field(default_factory=list)


class DecisionCandidateRead(BaseModel):
    """A model proposal that is never persisted as the user's decision."""

    decision_id: str
    revision: int
    question: str
    options: list[str]
    criteria: list[str]
    selected_option: str | None = None
    rationale: str
    provider: str
    model: str
    fallback: bool = False
    fallback_reason: str | None = None


class DecisionModelTarget(BaseModel):
    provider: str
    model: str
    endpoint: str
    policy_version: str
    max_input_bytes: int
    max_output_tokens: int


class DecisionModelPreview(BaseModel):
    decision_id: str
    decision_revision: int
    fingerprint: str
    target: DecisionModelTarget
    question: str
    options: list[str]
    criteria: list[str]
    assumptions: str


class DecisionModelConsent(_Strict):
    request_key: UUID
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirmed: Literal[True]


class DecisionModelTaskRead(BaseModel):
    id: str
    status: str
    expires_at: datetime


class PlanRevisions(_Strict):
    # Clients may echo the authority metadata carried in PlanRead.input_revision_set
    # (evidence_version/evidence_refs/provenance/advice); those keys are
    # server-maintained and never accepted from this request.
    model_config = ConfigDict(extra="ignore")
    capacity_revision: int = Field(ge=0)
    ledger_revision: int = Field(ge=0)
    goal_revisions: dict[str, int] = Field(default_factory=dict)


class PlanActionInput(_Strict):
    id: UUID | None = None
    title: str = Field(min_length=1, max_length=500)
    goal_ids: list[str] = Field(default_factory=list, max_length=10)
    planned_minutes: int = Field(ge=0, le=10_080)
    week_start: date | None = None
    depends_on: list[str] = Field(default_factory=list, max_length=20)
    due_date: date | None = None
    expected_outcome: str = Field(default="", max_length=500)
    milestone_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    origin: Literal["manual", "career_learning"] = "manual"

    @field_validator("goal_ids", "depends_on")
    @classmethod
    def unique_values(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("关联项不能重复")
        return values


class PlanActionRead(BaseModel):
    id: str
    title: str
    goal_ids: list[str]
    planned_minutes: int
    week_start: date
    depends_on: list[str]
    due_date: date | None
    expected_outcome: str = ""
    milestone_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    origin: str
    actual_minutes: int = 0
    unknown_entries: int = 0
    completed: bool = False


class PlanInput(_Strict):
    request_key: UUID
    week_start: date
    goal_ids: list[str] = Field(default_factory=list, max_length=20)
    actions: list[PlanActionInput] = Field(default_factory=list, max_length=50)
    revisions: PlanRevisions
    replaces: list[str] = Field(default_factory=list, max_length=50)


class PlanDraftUpdate(_Strict):
    plan_id: str
    revision: int = Field(ge=1)
    goal_ids: list[str] = Field(default_factory=list, max_length=20)
    actions: list[PlanActionInput] = Field(default_factory=list, max_length=50)
    revisions: PlanRevisions
    retired_action_ids: list[str] = Field(default_factory=list, max_length=50)


class PlanActivate(_Strict):
    plan_id: str
    revision: int = Field(ge=1)
    revisions: PlanRevisions
    replaces: list[str] = Field(default_factory=list, max_length=50)


class PlanStatusInput(_Strict):
    plan_id: str
    revision: int = Field(ge=1)
    status: Literal["paused", "active", "cancelled"]
    revisions: PlanRevisions


class PlanProgressFields(_Strict):
    occurred_on: date
    actual_minutes: int | None = Field(default=None, ge=0, le=60_000)
    outcome: str = Field(default="", max_length=2000)
    completed: bool = False


class PlanProgress(PlanProgressFields):
    plan_id: str
    revision: int = Field(ge=1)
    request_key: UUID
    action_id: UUID
    historical: bool = False
    revisions: PlanRevisions


class PlanProgressUpdate(_Strict):
    request_key: UUID
    revision: int = Field(ge=1)
    ledger_revision: int = Field(ge=0)
    entry: PlanProgressFields | None


class PlanProgressRead(PlanProgressFields):
    id: str
    plan_id: str
    action_id: str
    action_title: str
    revision: int
    withdrawn: bool


class PlanRead(BaseModel):
    id: str
    logical_key: str
    week_start: date
    week_end: date
    time_zone: str
    revision: int
    status: str
    feasibility: str
    goal_ids: list[str]
    actions: list[PlanActionRead]
    can_record_history: bool = False
    capacity_minutes: int | None
    spent_minutes: int
    reserved_minutes: int
    available_minutes: int | None
    ledger_revision: int
    capacity_revision: int
    input_revision_set: dict
    conflicts: list[str] = Field(default_factory=list)
    needs_replan: bool = False
    review_state: Literal["current", "needs_review"] = "current"
    created_at: datetime


class CareerAdoption(_Strict):
    request_key: UUID
    plan_id: str
    revision: int = Field(ge=1)
    learning_id: str
    goal_id: str
    title: str = Field(min_length=1, max_length=500)
    planned_minutes: int = Field(ge=1, le=10_080)
    week_start: date
    revisions: PlanRevisions


class CareerActivation(_Strict):
    """One approved career-learning step activated through the shared ledger."""

    request_key: UUID
    learning_id: str = Field(min_length=1, max_length=36)
    goal_id: str = Field(min_length=1, max_length=36)
    title: str = Field(min_length=1, max_length=500)
    planned_minutes: int = Field(ge=1, le=10_080)
    week_start: date
    revisions: PlanRevisions
    plan_id: str | None = None
    plan_revision: int | None = Field(default=None, ge=1)
