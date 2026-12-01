"""Freeze the provenance of pending profile edits."""

import sqlalchemy as sa
from alembic import context, op

revision = "a6b4f4c9d321"
down_revision = "a6b3f4c9d321"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode():
        columns = sa.inspect(op.get_bind()).get_columns("profile_update_proposals")
        if any(column["name"] == "input_snapshot" for column in columns):
            return
    op.add_column("profile_update_proposals", sa.Column("input_snapshot", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("profile_update_proposals") as table:
        table.drop_column("input_snapshot")
