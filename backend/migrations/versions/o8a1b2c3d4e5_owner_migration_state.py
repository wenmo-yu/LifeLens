"""Track per-owner migration state for startup and production gates (K27/F9).

Additive table only; existing databases without the table keep working and the
first check computes/quarantines the owner state from real legacy rows.

Revision ID: o8a1b2c3d4e5
Revises: n7a1b2c3d4e5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "o8a1b2c3d4e5"
down_revision = "n7a1b2c3d4e5"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table("owner_migration_states"):
        op.create_table(
            "owner_migration_states",
            sa.Column("owner_id", sa.String(128), primary_key=True),
            sa.Column("step", sa.String(96), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("reason", sa.String(255), nullable=False, server_default=""),
            sa.Column("report", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_owner_migration_states_status",
            "owner_migration_states",
            ["status", "updated_at"],
        )


def downgrade() -> None:
    if _has_table("owner_migration_states"):
        op.drop_table("owner_migration_states")
