"""Extend single-use consent to explicitly selected personal sources."""

import sqlalchemy as sa
from alembic import op

revision = "e4a81c3bd067"
down_revision = "c24f64e93ae2"
branch_labels = None
depends_on = None
TABLE = "personal_decision_model_tasks"
SCHEDULES = "personal_review_schedules"


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns(TABLE)}
    if "operation" not in columns:
        op.add_column(TABLE, sa.Column(
            "operation", sa.String(32), nullable=False, server_default="decision",
        ))
    if "selection" not in columns:
        op.add_column(TABLE, sa.Column("selection", sa.JSON(), nullable=True))
    schedule_columns = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns(SCHEDULES)
    }
    if "model_grant" not in schedule_columns:
        op.add_column(SCHEDULES, sa.Column("model_grant", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(SCHEDULES) as schedules:
        schedules.drop_column("model_grant")
    op.execute(sa.text("DELETE FROM personal_decision_model_tasks WHERE operation <> 'decision'"))
    with op.batch_alter_table(TABLE) as table:
        table.drop_column("selection")
        table.drop_column("operation")
