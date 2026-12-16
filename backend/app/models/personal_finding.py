"""M1 unified cognition kernel: evidence-backed findings, versions and citations.

``PersonalFinding`` is the sole authority for pending/reviewed cognition candidates.
``PersonalClaim`` remains the sole authority for confirmed personal knowledge. A
finding records provenance, review lineage and invalidation only; it never becomes
a second fact store for business consumers.
"""

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PersonalFinding(Base):
    __tablename__ = "personal_findings"
    __table_args__ = (
        UniqueConstraint("user_id", "identity_key", name="uq_personal_finding_identity"),
        Index("ix_personal_finding_review", "user_id", "status", "updated_at", "id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    identity_key: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(24), default="atomic")
    current_revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24), default="needs_review", index=True)
    claim_id: Mapped[str | None] = mapped_column(String(36), index=True)
    legacy_state: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PersonalFindingVersion(Base):
    """Immutable revision of a finding's candidate statement.

    ``known_to IS NULL`` marks the single current version. Statement changes and
    status changes advance ``revision``; only evidence-set/role/scope changes
    advance ``evidence_revision``. Replaying an identical input changes neither.
    """

    __tablename__ = "personal_finding_versions"
    __table_args__ = (
        UniqueConstraint("finding_id", "revision", name="uq_personal_finding_version"),
        Index("ix_personal_finding_current", "finding_id", "known_to"),
        CheckConstraint("revision >= 1", name="ck_personal_finding_revision"),
    )

    finding_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("personal_findings.id"), primary_key=True, index=True
    )
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    statement: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(32), default="self_report")
    modality: Mapped[str] = mapped_column(String(32), default="assertion")
    stance: Mapped[str | None] = mapped_column(String(16))
    topic_id: Mapped[str | None] = mapped_column(String(36), index=True)
    scene_scope: Mapped[str | None] = mapped_column(String(120))
    observed_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observed_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    date_precision: Mapped[str] = mapped_column(String(16), default="unknown")
    applicability: Mapped[str] = mapped_column(String(20), default="unknown")
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    known_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    known_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    limitation: Mapped[str | None] = mapped_column(Text)
    evidence_revision: Mapped[int] = mapped_column(Integer, default=1)
    manifest_hash: Mapped[str | None] = mapped_column(String(64))
    pipeline_version: Mapped[str | None] = mapped_column(String(32))
    quality_state: Mapped[str] = mapped_column(String(20), default="experimental")
    status_snapshot: Mapped[str] = mapped_column(String(24), default="needs_review")
    statement_hash: Mapped[str] = mapped_column(String(64))
    rejected: Mapped[bool] = mapped_column(Boolean, default=False)
    # Server-assigned authority of this Finding version; NULL = legacy row.
    provenance: Mapped[str | None] = mapped_column(String(24), nullable=True)


class FindingCitation(Base):
    """Exact evidence reference. Text is read from the authoritative source."""

    __tablename__ = "finding_citations"
    __table_args__ = (
        UniqueConstraint("finding_id", "finding_revision", "ref_key", name="uq_finding_citation"),
        Index(
            "ix_finding_citation_source",
            "user_id", "source_kind", "source_id", "source_version",
        ),
        CheckConstraint("span_start >= 0", name="ck_finding_span_start"),
        CheckConstraint("span_end > span_start", name="ck_finding_span_end"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    finding_id: Mapped[str] = mapped_column(String(36), index=True)
    finding_revision: Mapped[int] = mapped_column(Integer)
    source_kind: Mapped[str] = mapped_column(String(32))
    source_id: Mapped[str] = mapped_column(String(192))
    source_version: Mapped[str] = mapped_column(String(64))
    origin_hint: Mapped[str | None] = mapped_column(String(192))
    span_start: Mapped[int] = mapped_column(Integer)
    span_end: Mapped[int] = mapped_column(Integer)
    span_hash: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(16), default="self")
    role: Mapped[str] = mapped_column(String(16), default="support")
    identity_revision: Mapped[int | None] = mapped_column(Integer)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ref_key: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16), default="active")


class FindingEffect(Base):
    """Immutable, body-free receipt of one finding creation/reuse/skip effect."""

    __tablename__ = "finding_effects"
    __table_args__ = (UniqueConstraint("user_id", "effect_key", name="uq_finding_effect"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    job_id: Mapped[str | None] = mapped_column(String(36), index=True)
    unit_id: Mapped[str | None] = mapped_column(String(36), index=True)
    stage: Mapped[str] = mapped_column(String(16), default="extract")
    attempt_id: Mapped[str | None] = mapped_column(String(36), index=True)
    finding_id: Mapped[str | None] = mapped_column(String(36), index=True)
    finding_revision: Mapped[int | None] = mapped_column(Integer)
    effect_key: Mapped[str] = mapped_column(String(192))
    effect: Mapped[str] = mapped_column(String(24))
    reason_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FindingDecision(Base):
    """Idempotency receipt for finding review decisions.

    Stores no edited body or model input; after source deletion it cannot return
    any deleted original text.
    """

    __tablename__ = "finding_decisions"
    __table_args__ = (UniqueConstraint("user_id", "request_key", name="uq_finding_decision"),)

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_key: Mapped[str] = mapped_column(String(36), primary_key=True)
    finding_id: Mapped[str] = mapped_column(String(36), index=True)
    input_revision: Mapped[int] = mapped_column(Integer)
    input_digest: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(16))
    result_finding_revision: Mapped[int | None] = mapped_column(Integer)
    result_claim_id: Mapped[str | None] = mapped_column(String(36))
    result_claim_version: Mapped[int | None] = mapped_column(Integer)
    receipt_state: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PersonalTopic(Base):
    """Owner-scoped stable topic with migration mapping; M1 does no semantic merge."""

    __tablename__ = "personal_topics"
    __table_args__ = (
        UniqueConstraint("user_id", "topic_id", "revision", name="uq_personal_topic"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    topic_id: Mapped[str] = mapped_column(String(36))
    label: Mapped[str] = mapped_column(String(200))
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    semantic_key: Mapped[str | None] = mapped_column(String(120))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TopicMembership(Base):
    __tablename__ = "topic_memberships"
    __table_args__ = (
        UniqueConstraint(
            "topic_id", "finding_id", "finding_revision", "relation", "revision",
            name="uq_topic_membership",
        ),
        Index("ix_topic_membership_finding", "finding_id", "finding_revision"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    topic_id: Mapped[str] = mapped_column(String(36), index=True)
    finding_id: Mapped[str] = mapped_column(String(36), index=True)
    finding_revision: Mapped[int] = mapped_column(Integer)
    relation: Mapped[str] = mapped_column(String(16), default="support")
    stance: Mapped[str | None] = mapped_column(String(16))
    review_state: Mapped[str] = mapped_column(String(16), default="pending")
    revision: Mapped[int] = mapped_column(Integer, default=1)
