"""Add optimistic concurrency to existing learning progress."""

import sqlalchemy as sa
from alembic import context, op

revision = "a6b2f4c9d321"
down_revision = "a6b1f4c9d321"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode():
        columns = sa.inspect(op.get_bind()).get_columns("learning_progress")
        if any(column["name"] == "revision" for column in columns):
            return
    op.add_column(
        "learning_progress",
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    with op.batch_alter_table("learning_progress") as table:
        table.drop_column("revision")
