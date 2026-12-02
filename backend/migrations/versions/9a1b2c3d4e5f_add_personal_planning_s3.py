"""Add S3 goals, decisions and the shared weekly resource ledger."""

import sqlalchemy as sa
from alembic import context, op

revision = "9a1b2c3d4e5f"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = (
        set() if context.is_offline_mode() else set(sa.inspect(op.get_bind()).get_table_names())
    )
    if "personal_goals" not in tables:
        op.create_table(
            "personal_goals",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("title", sa.Text(), nullable=False),
            sa.Column("domain", sa.String(64), nullable=False),
            sa.Column("priority", sa.Integer(), nullable=False),
            sa.Column("success_criteria", sa.Text(), nullable=False),
            sa.Column("target_date", sa.Date()),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_goal_request"),
        )
        op.create_index("ix_personal_goals_owner", "personal_goals",
                        ["user_id", "deleted_at", "status"])
    if "personal_decisions" not in tables:
        op.create_table(
            "personal_decisions",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("question", sa.Text(), nullable=False),
            sa.Column("options", sa.JSON(), nullable=False),
            sa.Column("criteria", sa.JSON(), nullable=False),
            sa.Column("assumptions", sa.Text(), nullable=False),
            sa.Column("selected_option", sa.Text()),
            sa.Column("rationale", sa.Text(), nullable=False),
            sa.Column("decided_at", sa.DateTime(timezone=True)),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_decision_request"),
        )
        op.create_index("ix_personal_decisions_owner", "personal_decisions",
                        ["user_id", "deleted_at", "created_at"])
    if "personal_plan_ledgers" not in tables:
        op.create_table(
            "personal_plan_ledgers",
            sa.Column("user_id", sa.String(128), primary_key=True),
            sa.Column("week_start", sa.Date(), primary_key=True),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    if "personal_plans" not in tables:
        op.create_table(
            "personal_plans",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("logical_key", sa.String(36), nullable=False),
            sa.Column("week_start", sa.Date(), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("goal_ids", sa.JSON(), nullable=False),
            sa.Column("actions", sa.JSON(), nullable=False),
            sa.Column("input_revision_set", sa.JSON(), nullable=False),
            sa.Column("feasibility", sa.String(32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_plan_request"),
            sa.UniqueConstraint("user_id", "logical_key", "revision",
                                name="uq_personal_plan_version"),
        )
        op.create_index("ix_personal_plans_owner", "personal_plans",
                        ["user_id", "week_start", "status"])
    if "personal_plan_logs" not in tables:
        op.create_table(
            "personal_plan_logs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("plan_id", sa.String(36), nullable=False),
            sa.Column("action_id", sa.String(36), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("occurred_on", sa.Date(), nullable=False),
            sa.Column("actual_minutes", sa.Integer()),
            sa.Column("outcome", sa.Text(), nullable=False),
            sa.Column("completed", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_plan_log_request"),
        )
        op.create_index("ix_personal_plan_logs_action", "personal_plan_logs",
                        ["user_id", "plan_id", "action_id"])


def downgrade() -> None:
    for name in (
        "personal_plan_logs", "personal_plans", "personal_plan_ledgers",
        "personal_decisions", "personal_goals",
    ):
        op.drop_table(name)
