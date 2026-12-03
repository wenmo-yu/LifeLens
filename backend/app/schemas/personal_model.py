"""Request and response contracts for explicitly selected model inputs."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.career_documents import Section
from app.schemas.personal_planning import (
    DecisionModelConsent,
    DecisionModelTarget,
    PlanActionInput,
    PlanRevisions,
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


class PlanSelection(_Strict):
    operation: Literal["plan_options"]
    week: date
    goal_ids: list[UUID] = Field(min_length=1, max_length=6)
    plan_id: UUID | None = None
    claim_ids: list[UUID] = Field(default_factory=list, max_length=5)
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
    decision_ids: list[UUID] = Field(default_factory=list, max_length=5)
    career_entry_ids: list[UUID] = Field(default_factory=list, max_length=5)
    question: Note | None = None
    history_ids: list[UUID] = Field(default_factory=list, max_length=4)


class RankSelection(_Strict):
    operation: Literal["personal_embedding", "personal_rerank"]
    query: Note
    record_ids: list[UUID] = Field(min_length=2, max_length=5)


ModelSelection = Annotated[
    InterviewSelection | ImportSelection | PlanSelection | ReviewSelection | BriefSelection
    | RankSelection,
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


class ExtractEdit(_Strict):
    index: int = Field(ge=0, le=9)
    text: str = Field(min_length=1, max_length=500)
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
    id: str
    kind: str
    approval_status: Literal["confirmed"]
