"""Bind an explicit confirmation of self-assessment to a single approval."""

import sqlalchemy as sa
from alembic import context, op

revision = "a6b5f4c9d321"
down_revision = "a6b4f4c9d321"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode():
        columns = sa.inspect(op.get_bind()).get_columns("agent_approvals")
        if any(column["name"] == "self_assessment_confirmed" for column in columns):
            return
    op.add_column("agent_approvals", sa.Column(
        "self_assessment_confirmed", sa.Boolean(), nullable=False, server_default=sa.false(),
    ))


def downgrade() -> None:
    with op.batch_alter_table("agent_approvals") as table:
        table.drop_column("self_assessment_confirmed")
