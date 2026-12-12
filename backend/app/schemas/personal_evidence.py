"""Typed, versioned evidence references and explicit use actions."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvidenceRef(StrictModel):
    kind: Literal[
        "chat_message",
        "chat_insight",
        "record",
        "claim",
        "import_item",
        "interview_answer",
        "finding",
        "review_feedback",
    ]
    source_id: str = Field(min_length=1, max_length=128)
    source_version: str = Field(min_length=1, max_length=64)
    span_start: int | None = Field(default=None, ge=0)
    span_end: int | None = Field(default=None, ge=0)
    span_hash: str | None = None
    subject: Literal["self", "other", "unknown"] = "self"
    identity_revision: int | None = None


class EvidenceUse(StrictModel):
    action: Literal[
        "local_view",
        "review_evidence",
        "model_context",
        "model_self_evidence",
        "assistant",
        "planning",
        "review",
        "export",
    ]
    purpose: Literal["self", "planning", "export"] | None = None
    recipient_fingerprint: str | None = None
    authorization_id: str | None = None
    valid_at: date | None = None
    known_at: datetime | None = None
