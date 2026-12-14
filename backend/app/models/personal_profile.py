"""S2 个人档案：来源批次、导入消息和时序陈述。"""

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PersonalImportBatch(Base):
    __tablename__ = "personal_import_batches"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_personal_import_request"),
        Index("ix_personal_import_owner", "user_id", "deleted_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128))
    request_key: Mapped[str] = mapped_column(String(36))
    source_hash: Mapped[str] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(255))
    source_format: Mapped[str] = mapped_column(String(32))
    summary: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PersonalImportMessage(Base):
    __tablename__ = "personal_import_messages"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "identity",
            "content_version",
            name="uq_personal_import_identity",
        ),
        Index("ix_personal_import_messages_batch", "batch_id", "identity"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128))
    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("personal_import_batches.id"))
    identity: Mapped[str] = mapped_column(String(128))
    content_version: Mapped[str] = mapped_column(String(64))
    message_id: Mapped[str | None] = mapped_column(String(128))
    parent_id: Mapped[str | None] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(32))
    branch: Mapped[str] = mapped_column(String(128))
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    content: Mapped[str] = mapped_column(Text)
    primary_branch: Mapped[bool] = mapped_column(default=False)


class PersonalImportMessageSource(Base):
    """Second and later source associations for one existing imported message."""

    __tablename__ = "personal_import_message_sources"
    __table_args__ = (UniqueConstraint("owner_id", "message_id", "batch_id", "identity"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), index=True)
    message_id: Mapped[str] = mapped_column(String(36), index=True)
    batch_id: Mapped[str] = mapped_column(String(36))
    identity: Mapped[str] = mapped_column(String(128))
    content_version: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PersonalClaim(Base):
    __tablename__ = "personal_claims"
    __table_args__ = (
        Index("ix_personal_claims_owner", "user_id", "deleted_at", "subject_key"),
        UniqueConstraint("user_id", "request_key", name="uq_personal_claim_request"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128))
    request_key: Mapped[str] = mapped_column(String(36))
    subject_key: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))
    privacy_scope: Mapped[str] = mapped_column(String(32))
    allowed_purposes: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    revision: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PersonalClaimVersion(Base):
    __tablename__ = "personal_claim_versions"
    __table_args__ = (
        UniqueConstraint("claim_id", "revision", name="uq_personal_claim_version"),
        Index(
            "ix_personal_claim_versions_time",
            "user_id",
            "subject_key",
            "known_from",
            "known_to",
        ),
    )

    claim_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("personal_claims.id"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128))
    subject_key: Mapped[str] = mapped_column(String(120))
    value: Mapped[dict] = mapped_column(JSON)
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    date_precision: Mapped[str] = mapped_column(String(16))
    known_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    known_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    approval_status: Mapped[str] = mapped_column(String(32))
    source_refs: Mapped[list] = mapped_column(JSON)
    supersedes_id: Mapped[str | None] = mapped_column(String(36))
    context_excerpt: Mapped[str] = mapped_column(Text)
    # Server-assigned authority of this fragment; NULL = legacy row (never set by
    # any post-migration writer). Provenance is a property of the OBJECT, not of
    # a mutable edge, so presence/absence of an edge can never redefine it.
    provenance: Mapped[str | None] = mapped_column(String(24), nullable=True)
