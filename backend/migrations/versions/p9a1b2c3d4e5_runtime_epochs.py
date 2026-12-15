"""Persist monotonic data/restore epochs for backup integrity (F8).

Revision ID: p9a1b2c3d4e5
Revises: o8a1b2c3d4e5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p9a1b2c3d4e5"
down_revision = "o8a1b2c3d4e5"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table("runtime_epochs"):
        op.create_table(
            "runtime_epochs",
            sa.Column("kind", sa.String(32), primary_key=True),
            sa.Column("value", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    if _has_table("runtime_epochs"):
        op.drop_table("runtime_epochs")
