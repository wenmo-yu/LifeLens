from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.personal_profile import ClaimVersions


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=128)
    title: str = Field(default="", max_length=200)
    workspace_id: str = Field(default="default", max_length=36)


class SessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    workspace_id: str
    title: str
    head_revision: int
    history_epoch: int = 0
    runtime_generation: int
    status: str
    created_at: datetime
    updated_at: datetime


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    session_id: str
    run_id: str | None
    role: Literal["user", "assistant", "tool"]
    content: str
    citations: list
    message_seq: int
    created_at: datetime


class PersonalSourceSelection(BaseModel):
    """Explicit, run-scoped personal source authorization submitted by the user."""

    model_config = ConfigDict(extra="forbid")

    purpose: Literal["self", "planning", "export"] = "self"
    source_types: list[Literal["record", "claim", "goal", "decision", "career"]] = Field(
        default_factory=list, max_length=5,
    )
    record_ids: list[str] = Field(default_factory=list, max_length=5)
    claim_ids: list[str] = Field(default_factory=list, max_length=10)
    claim_versions: ClaimVersions = Field(default_factory=dict)
    goal_ids: list[str] = Field(default_factory=list, max_length=6)
    decision_ids: list[str] = Field(default_factory=list, max_length=10)
    career_entry_ids: list[str] = Field(default_factory=list, max_length=10)
    ledger_week: date | None = None
    budget: int = Field(default=4000, ge=500, le=100_000)


class TurnCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=20_000)
    personal_selection: PersonalSourceSelection | None = None
    personal_fingerprint: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class ApprovalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    user_id: str
    session_id: str | None
    invocation_id: str
    tool: str
    args_digest: str
    scope: str
    status: str
    created_at: datetime
    decided_at: datetime | None


class ApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=128)
    approve: bool
    approval_id: str = Field(min_length=1, max_length=36)
    confirm_self_assessment: bool = False


class ApprovalPreview(BaseModel):
    tool: Literal[
        "save_career_note", "write_workspace_file", "save_career_report", "save_career_document",
        "save_job_analysis", "save_profile_proposal", "update_learning_progress",
        "activate_career_learning",
    ]
    target: str
    content: str
    expected_version: str | None = None
    requires_self_assessment_confirmation: bool = False


class FileEffectDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=128)
    confirm: bool


class ArtifactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    session_id: str | None
    run_id: str
    kind: str
    title: str
    content: str
    citations: list
    created_at: datetime
