"""S4 周期复盘、产物版本与选择性迁移批次。"""

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PersonalReview(Base):
    __tablename__ = "personal_reviews"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_personal_review_request"),
        UniqueConstraint("user_id", "period_type", "period_start", "revision",
                         name="uq_personal_review_period_version"),
        Index("ix_personal_reviews_owner", "user_id", "period_type", "period_start"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_key: Mapped[str] = mapped_column(String(36), nullable=False)
    period_type: Mapped[str] = mapped_column(String(16), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    time_zone: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(nullable=False)
    input_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False)
    findings: Mapped[str] = mapped_column(Text, nullable=False, default="")
    next_adjustment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PersonalArtifact(Base):
    __tablename__ = "personal_artifacts"
    __table_args__ = (
        UniqueConstraint("user_id", "id", "version", name="uq_personal_artifact_version"),
        Index("ix_personal_artifacts_owner", "user_id", "artifact_type", "deleted_at"),
    )

    version_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    artifact_type: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    input_manifest: Mapped[dict] = mapped_column(JSON, nullable=False)
    source_refs: Mapped[list] = mapped_column(JSON, nullable=False)
    privacy_scope: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PersonalReviewSchedule(Base):
    __tablename__ = "personal_review_schedules"
    __table_args__ = (
        UniqueConstraint("user_id", "period_type", name="uq_personal_review_schedule"),
        Index("ix_personal_review_schedules_due", "status", "period_start"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    period_type: Mapped[str] = mapped_column(String(16), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    model_grant: Mapped[dict | None] = mapped_column(JSON)


class PersonalMigrationBatch(Base):
    __tablename__ = "personal_migration_batches"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_personal_migration_request"),
        Index("ix_personal_migrations_owner", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_key: Mapped[str] = mapped_column(String(36), nullable=False)
    source_schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False)
    mapping: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PersonalReviewFeedback(Base):
    """User feedback on a review observation; each revision is an exact source."""

    __tablename__ = "personal_review_feedback"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_personal_review_feedback_request"),
        UniqueConstraint("user_id", "feedback_id", "revision",
                         name="uq_personal_review_feedback_version"),
        Index("ix_personal_review_feedback_owner", "user_id", "review_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_key: Mapped[str] = mapped_column(String(36), nullable=False)
    feedback_id: Mapped[str] = mapped_column(String(36), nullable=False)
    review_id: Mapped[str] = mapped_column(String(36), nullable=False)
    target_key: Mapped[str] = mapped_column(String(120), nullable=False)
    verdict: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    finding_id: Mapped[str | None] = mapped_column(String(36))
    revision: Mapped[int] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
