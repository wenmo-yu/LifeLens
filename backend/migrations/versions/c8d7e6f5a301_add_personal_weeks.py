"""Add the private weekly plan, versions, and actual action logs."""

import sqlalchemy as sa
from alembic import context, op

revision = "c8d7e6f5a301"
down_revision = "b7c6e5d4a301"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = (
        set() if context.is_offline_mode() else set(sa.inspect(op.get_bind()).get_table_names())
    )
    if "personal_weeks" not in tables:
        op.create_table(
            "personal_weeks",
            sa.Column("user_id", sa.String(128), primary_key=True),
            sa.Column("week_start", sa.Date(), primary_key=True),
            sa.Column("time_zone", sa.String(128), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("draft_goal", sa.Text()),
            sa.Column("draft_source_revision", sa.Integer()),
        )
    if "personal_week_versions" not in tables:
        op.create_table(
            "personal_week_versions",
            sa.Column("user_id", sa.String(128), primary_key=True),
            sa.Column("week_start", sa.Date(), primary_key=True),
            sa.Column("revision", sa.Integer(), primary_key=True),
            sa.Column("known_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("goal", sa.Text(), nullable=False),
            sa.Column("capacity_minutes", sa.Integer(), nullable=False),
            sa.Column("source_record_id", sa.String(36)),
            sa.Column("source_record_revision", sa.Integer()),
            sa.Column("actions", sa.JSON(), nullable=False),
            sa.ForeignKeyConstraint(
                ["user_id", "week_start"],
                ["personal_weeks.user_id", "personal_weeks.week_start"],
            ),
        )
    if "personal_week_logs" not in tables:
        op.create_table(
            "personal_week_logs",
            sa.Column("user_id", sa.String(128), primary_key=True),
            sa.Column("week_start", sa.Date(), primary_key=True),
            sa.Column("revision", sa.Integer(), primary_key=True),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("action_id", sa.String(36), nullable=False),
            sa.Column("occurred_on", sa.Date(), nullable=False),
            sa.Column("actual_minutes", sa.Integer()),
            sa.Column("outcome", sa.Text(), nullable=False),
            sa.Column("completed", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(
                ["user_id", "week_start"],
                ["personal_weeks.user_id", "personal_weeks.week_start"],
            ),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_week_log_request"),
        )


def downgrade() -> None:
    op.drop_table("personal_week_logs")
    op.drop_table("personal_week_versions")
    op.drop_table("personal_weeks")
