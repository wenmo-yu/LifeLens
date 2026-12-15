"""Per-owner migration state used to fence the new authority after cutover (F9)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class OwnerMigrationState(Base):
    """Durable owner-level cutover status (ready / pending / failed).

    The row is the single source of truth for whether an owner's new
    cognition jobs and personal Agent runs may write under the unified
    authority. ``report`` stores only counts and plan-authority summaries,
    never source bodies or credentials.
    """

    __tablename__ = "owner_migration_states"
    __table_args__ = (
        Index("ix_owner_migration_states_status", "status", "updated_at"),
    )

    owner_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    step: Mapped[str] = mapped_column(String(96), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    report: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
