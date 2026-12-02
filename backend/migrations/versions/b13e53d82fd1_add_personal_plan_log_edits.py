"""Keep an audit trail for corrected and withdrawn personal planning logs."""

import sqlalchemy as sa
from alembic import op

revision = "b13e53d82fd1"
down_revision = "ad1e2f3b4c5d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    plan_columns = {column["name"] for column in inspector.get_columns("personal_plans")}
    if "was_activated" not in plan_columns:
        op.add_column("personal_plans", sa.Column(
            "was_activated", sa.Boolean(), nullable=False, server_default=sa.false(),
        ))
        op.execute(sa.text(
            "UPDATE personal_plans SET was_activated = true WHERE status = 'active'"
        ))
    log_columns = {column["name"] for column in inspector.get_columns("personal_plan_logs")}
    for column in (
        sa.Column("revision", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("withdrawn", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("edits", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    ):
        if column.name not in log_columns:
            op.add_column("personal_plan_logs", column)


def downgrade() -> None:
    op.drop_column("personal_plan_logs", "edits")
    op.drop_column("personal_plan_logs", "withdrawn")
    op.drop_column("personal_plan_logs", "revision")
    op.drop_column("personal_plans", "was_activated")
