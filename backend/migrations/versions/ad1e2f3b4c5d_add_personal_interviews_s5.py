"""Add persistent resumable personal interviews.

Revision ID: ad1e2f3b4c5d
Revises: 9c1d2e3f4a5b
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "ad1e2f3b4c5d"
down_revision = "9c1d2e3f4a5b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "personal_interviews" not in tables:
        op.create_table(
            "personal_interviews",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("topic", sa.Text(), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("questions", sa.JSON(), nullable=False),
            sa.Column("answers", sa.JSON(), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_interview_request"),
        )
    indexes = {
        item["name"]
        for item in sa.inspect(op.get_bind()).get_indexes("personal_interviews")
    }
    if "ix_personal_interviews_owner" not in indexes:
        op.create_index(
            "ix_personal_interviews_owner", "personal_interviews",
            ["user_id", "deleted_at", "status"],
        )


def downgrade() -> None:
    op.drop_index("ix_personal_interviews_owner", table_name="personal_interviews")
    op.drop_table("personal_interviews")
