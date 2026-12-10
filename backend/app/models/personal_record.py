from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PersonalRecord(Base):
    __tablename__ = "personal_records"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_personal_record_request"),
        Index("ix_personal_records_owner_order", "user_id", "deleted_at", "recorded_at", "id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128))
    request_key: Mapped[str] = mapped_column(String(36))
    request_hash: Mapped[str | None] = mapped_column(String(64))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int]
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PersonalRecordVersion(Base):
    __tablename__ = "personal_record_versions"

    record_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("personal_records.id"),
        primary_key=True,
    )
    revision: Mapped[int] = mapped_column(primary_key=True)
    body: Mapped[str] = mapped_column(Text)
    event_date: Mapped[date | None] = mapped_column(Date)
    source_note: Mapped[str | None] = mapped_column(String(120))
    # Independent subject classification. Personal records are self-authored by
    # default; source_note stays free text and never decides identity.
    material_subject: Mapped[str] = mapped_column(String(16), default="self")
