"""M1 generic analysis task models.

Reuses the proven lease/budget/authorisation algorithms from ChatAnalysis without
inheriting its chat-only ``session_id`` foreign key. No fake chat session is
created for personal records, interviews or AI conversations.
"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class IntelligenceJob(Base):
    """One owner-authorised analysis task with a frozen manifest and budget."""

    __tablename__ = "intelligence_jobs"
    __table_args__ = (UniqueConstraint("user_id", "request_key", name="uq_intelligence_job"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    request_key: Mapped[str] = mapped_column(String(36))
    fingerprint: Mapped[str] = mapped_column(String(64))
    # Binds owner + exact material versions/spans + purpose + budget + recipient +
    # capability to one authorisation. Re-verified before every dispatch.
    authorization_fingerprint: Mapped[str] = mapped_column(String(64), default="")
    level: Mapped[str] = mapped_column(String(8), default="L1")
    # B1: the operation handler that renders/validates this job's model call.
    # extraction (default) or synthesis; both share one authorisation/budget.
    operation: Mapped[str] = mapped_column(String(24), default="extraction")
    mode: Mapped[str] = mapped_column(String(24), default="extraction")
    purpose: Mapped[str] = mapped_column(String(64), default="self")
    target_fingerprint: Mapped[str] = mapped_column(String(64))
    target_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    policy: Mapped[str] = mapped_column(String(32), default="")
    prompt_version: Mapped[str] = mapped_column(String(32), default="")
    schema_version: Mapped[str] = mapped_column(String(32), default="")
    pipeline_version: Mapped[str] = mapped_column(String(32), default="")
    selection: Mapped[dict] = mapped_column(JSON, default=dict)
    manifest_hash: Mapped[str] = mapped_column(String(64))
    token_id: Mapped[str | None] = mapped_column(String(36))
    grant_id: Mapped[str | None] = mapped_column(String(36))
    authorization_expiry: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deletion_epoch: Mapped[int] = mapped_column(Integer, default=0)
    execution_state: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    review_state: Mapped[str] = mapped_column(String(20), default="none")
    billing_state: Mapped[str] = mapped_column(String(20), default="available")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    budget: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class IntelligenceUnit(Base):
    """One versioned analysis segment with ordered target/context refs."""

    __tablename__ = "intelligence_units"
    __table_args__ = (
        # A re-authorised job creates a fresh, immutable unit set that reuses
        # positions from 0. The authorisation revision is part of the identity.
        UniqueConstraint("job_id", "authorized_revision", "position",
                         name="uq_intelligence_unit_position"),
        Index("ix_intelligence_unit_queue", "status", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    position: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(16), default="extract")
    # B3: the job revision whose frozen manifest this unit belongs to. A
    # re-authorised job must not dispatch a unit from the old revision.
    authorized_revision: Mapped[int] = mapped_column(Integer, default=1)
    target_refs: Mapped[list] = mapped_column(JSON, default=list)
    context_refs: Mapped[list] = mapped_column(JSON, default=list)
    context_hash: Mapped[str] = mapped_column(String(64))
    coverage_key: Mapped[str] = mapped_column(String(64), index=True)
    group_key: Mapped[str | None] = mapped_column(String(160))
    # Legacy coverage estimate, kept for older readers. ``reserve_upper_bound``
    # is the real ceiling (input upper bound + granted max output) frozen at
    # authorisation; dispatch may never exceed it (D3).
    reserve_estimate: Mapped[int] = mapped_column(Integer, default=0)
    reserve_upper_bound: Mapped[int | None] = mapped_column(Integer)
    # D1: the two frozen digests. evidence_digest describes the visible masked
    # view; outbound_digest covers the complete execution contract.
    evidence_digest: Mapped[str | None] = mapped_column(String(64))
    outbound_digest: Mapped[str | None] = mapped_column(String(64))
    input_upper_bound: Mapped[int | None] = mapped_column(Integer)
    output_upper_bound: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    attempt_no: Mapped[int] = mapped_column(Integer, default=0)
    lease_id: Mapped[str | None] = mapped_column(String(36))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fence: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class IntelligenceAttempt(Base):
    """Immutable receipt of one real model call; never overwritten."""

    __tablename__ = "intelligence_attempts"
    __table_args__ = (
        UniqueConstraint("unit_id", "attempt_no", name="uq_intelligence_attempt"),
        Index("ix_intelligence_attempt_job", "job_id", "billing_state"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(String(36), index=True)
    unit_id: Mapped[str] = mapped_column(String(36), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    lease_id: Mapped[str | None] = mapped_column(String(36))
    fence: Mapped[str] = mapped_column(String(64), default="")
    payload_hash: Mapped[str] = mapped_column(String(64))
    target_fingerprint: Mapped[str] = mapped_column(String(64))
    reserved_tokens: Mapped[int] = mapped_column(Integer, default=0)
    # The original conservative ceiling is never overwritten by the actuals;
    # real usage lives in actual_in/actual_out (D3).
    reserved_upper_bound: Mapped[int | None] = mapped_column(Integer)
    actual_in: Mapped[int | None] = mapped_column(Integer)
    actual_out: Mapped[int | None] = mapped_column(Integer)
    billing_state: Mapped[str] = mapped_column(String(20), default="held")
    dispatch_state: Mapped[str] = mapped_column(String(20), default="queued")
    error_code: Mapped[str | None] = mapped_column(String(80))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IntelligenceCoverage(Base):
    """Successful, settled coverage receipt for a complete ordered manifest."""

    __tablename__ = "intelligence_coverage"
    __table_args__ = (UniqueConstraint("user_id", "coverage_key", name="uq_intelligence_coverage"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    coverage_key: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(20), default="success")
    latest_attempt_id: Mapped[str | None] = mapped_column(String(36))
    unit_fingerprint: Mapped[str | None] = mapped_column(String(64))
    candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
