"""Track evidence and profile build revisions without backfilling unknown provenance."""

import sqlalchemy as sa
from alembic import context, op

revision = "a6b1f4c9d321"
down_revision = "b6c7d8e9f0a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if (
        not context.is_offline_mode()
        and sa.inspect(op.get_bind()).has_table("profile_build_states")
    ):
        return
    op.create_table(
        "profile_build_states",
        sa.Column("user_id", sa.String(length=128), primary_key=True),
        sa.Column("evidence_revision", sa.Integer(), nullable=False),
        sa.Column("profile_revision", sa.Integer(), nullable=False),
        sa.Column("built_from_evidence_revision", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
    )


def downgrade() -> None:
    op.drop_table("profile_build_states")
