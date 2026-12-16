"""API structures for resumable personal interviews."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

InterviewStatus = Literal["active", "paused", "completed"]
QuestionStatus = Literal["open", "answered", "skipped", "superseded", "withdrawn"]

_QuestionText = Annotated[str, Field(min_length=1, max_length=500)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InterviewInput(_Strict):
    request_key: UUID
    topic: str = Field(min_length=1, max_length=200)
    questions: list[_QuestionText] = Field(min_length=1, max_length=20)
    # K26: optional ids of current interview question candidates returned by
    # GET /personal/intelligence/interview/questions. The server re-resolves
    # each id against the current unified Finding authority and copies the
    # binding itself; client-provided binding metadata is never trusted.
    candidate_ids: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("questions")
    @classmethod
    def unique_questions(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("问题不能重复")
        return values


class InterviewAnswerInput(_Strict):
    request_key: UUID
    revision: int = Field(ge=1)
    question_id: str = Field(min_length=1, max_length=36)
    answer: str = Field(default="", max_length=4000)
    skipped: bool = False

    @field_validator("answer")
    @classmethod
    def trim_answer(cls, value: str) -> str:
        return value.strip()


class InterviewStatusInput(_Strict):
    revision: int = Field(ge=1)
    status: InterviewStatus


class InterviewQuestionRead(BaseModel):
    id: str
    prompt: str
    answer: str | None = None
    skipped: bool = False
    answered_at: datetime | None = None
    # K26 question state / binding / answer version (additive fields).
    status: str = "open"
    origin: str = "user"
    answer_revision: int | None = None
    finding_id: str | None = None
    binding: dict = Field(default_factory=dict)
    state_history: list[dict] = Field(default_factory=list)


class InterviewRead(BaseModel):
    id: str
    topic: str
    status: str
    revision: int
    questions: list[InterviewQuestionRead]
    answered_count: int
    skipped_count: int
    remaining_count: int
    created_at: datetime
    updated_at: datetime
    question_contract: str = "k26-interview-v1"
