"""First-run sample workspace status and load/clear results."""

from datetime import date

from pydantic import BaseModel, Field


class SampleWorkspaceCounts(BaseModel):
    records: int = 0
    claims: int = 0
    goals: int = 0
    actions: int = 0
    reviews: int = 0


class SampleWorkspaceRead(BaseModel):
    loaded: bool
    eligible: bool
    week_start: date | None = None
    counts: SampleWorkspaceCounts | None = None


class SampleWorkspaceCleared(BaseModel):
    cleared: bool
    removed: dict[str, int] = Field(default_factory=dict)
