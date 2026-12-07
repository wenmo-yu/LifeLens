"""Add week corrections, daily budgets, goal milestones and decision follow-ups."""

import sqlalchemy as sa
from alembic import op

revision = "1c6e28a4fb53"
down_revision = "a38f7b9d2604"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("personal_week_logs")
    }
    if "supersedes_revision" not in columns:
        op.add_column("personal_week_logs", sa.Column("supersedes_revision", sa.Integer()))
    if "withdrawn" not in columns:
        op.add_column("personal_week_logs", sa.Column(
            "withdrawn", sa.Boolean(), nullable=False, server_default=sa.false(),
        ))

    versions = sa.inspect(op.get_bind()).get_columns("personal_week_versions")
    if "day_minutes" not in {column["name"] for column in versions}:
        op.add_column("personal_week_versions", sa.Column("day_minutes", sa.JSON()))
    goals = sa.inspect(op.get_bind()).get_columns("personal_goals")
    if "milestones" not in {column["name"] for column in goals}:
        op.add_column("personal_goals", sa.Column("milestones", sa.JSON()))
    decisions = sa.inspect(op.get_bind()).get_columns("personal_decisions")
    if "followups" not in {column["name"] for column in decisions}:
        op.add_column("personal_decisions", sa.Column("followups", sa.JSON()))


def downgrade() -> None:
    op.drop_column("personal_decisions", "followups")
    op.drop_column("personal_goals", "milestones")
    op.drop_column("personal_week_versions", "day_minutes")
    op.drop_column("personal_week_logs", "withdrawn")
    op.drop_column("personal_week_logs", "supersedes_revision")
