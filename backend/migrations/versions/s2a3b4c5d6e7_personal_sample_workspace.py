"""Add per-owner sample workspace manifest for first-run onboarding.

Revision ID: s2a3b4c5d6e7
Revises: r1a1b2c3d4e5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "s2a3b4c5d6e7"
down_revision = "r1a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("personal_sample_workspaces"):
        return
    op.create_table(
        "personal_sample_workspaces",
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("personal_sample_workspaces"):
        op.drop_table("personal_sample_workspaces")
