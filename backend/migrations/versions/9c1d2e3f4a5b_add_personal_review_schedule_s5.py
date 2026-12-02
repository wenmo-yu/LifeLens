"""Add durable personal review schedules.

Revision ID: 9c1d2e3f4a5b
Revises: 9b2c3d4e5f6a
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "9c1d2e3f4a5b"
down_revision = "9b2c3d4e5f6a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "personal_review_schedules" not in tables:
        op.create_table(
            "personal_review_schedules",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("period_type", sa.String(16), nullable=False),
            sa.Column("period_start", sa.Date(), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "period_type", name="uq_personal_review_schedule"),
        )
    indexes = {
        item["name"]
        for item in sa.inspect(op.get_bind()).get_indexes("personal_review_schedules")
    }
    if "ix_personal_review_schedules_due" not in indexes:
        op.create_index(
            "ix_personal_review_schedules_due", "personal_review_schedules",
            ["status", "period_start"],
        )


def downgrade() -> None:
    op.drop_index("ix_personal_review_schedules_due", table_name="personal_review_schedules")
    op.drop_table("personal_review_schedules")
