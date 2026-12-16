"""Structured dependency edges for source invalidation propagation.

The table stores references and state only; it never copies source text.
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PersonalDependency(Base):
    __tablename__ = "personal_dependencies"
    __table_args__ = (
        UniqueConstraint(
            "owner_id",
            "parent_kind",
            "parent_id",
            "parent_version",
            "child_kind",
            "child_id",
            "child_version",
            "edge_kind",
            name="uq_personal_dependency_edge",
        ),
        Index("ix_personal_dependency_parent", "owner_id", "parent_kind", "parent_id", "state"),
        Index("ix_personal_dependency_child", "owner_id", "child_kind", "child_id", "state"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), index=True)
    parent_kind: Mapped[str] = mapped_column(String(32))
    parent_id: Mapped[str] = mapped_column(String(192))
    parent_version: Mapped[str] = mapped_column(String(64))
    child_kind: Mapped[str] = mapped_column(String(32))
    child_id: Mapped[str] = mapped_column(String(192))
    child_version: Mapped[str] = mapped_column(String(64))
    edge_kind: Mapped[str] = mapped_column(String(32))
    # A4: provenance decides whether the absence of input edges is legal.
    # manual_independent / derived / legacy_unknown (default = legacy_unknown).
    provenance: Mapped[str] = mapped_column(String(24), default="legacy_unknown", index=True)
    # support / counter / context - the evidence role this edge carries.
    role: Mapped[str] = mapped_column(String(16), default="support")
    state: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(200))
