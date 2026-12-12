"""M3: append-only user feedback on review observations."""

import sqlalchemy as sa
from alembic import op

revision = "m3a1b2c3d4e5"
down_revision = "m2b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "personal_review_feedback" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "personal_review_feedback",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(128), nullable=False),
        sa.Column("request_key", sa.String(36), nullable=False),
        sa.Column("feedback_id", sa.String(36), nullable=False),
        sa.Column("review_id", sa.String(36), nullable=False),
        sa.Column("target_key", sa.String(120), nullable=False),
        sa.Column("verdict", sa.String(32), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("finding_id", sa.String(36)),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", "request_key",
                            name="uq_personal_review_feedback_request"),
        sa.UniqueConstraint("user_id", "feedback_id", "revision",
                            name="uq_personal_review_feedback_version"),
    )
    op.create_index(
        "ix_personal_review_feedback_owner", "personal_review_feedback",
        ["user_id", "review_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_personal_review_feedback_owner", "personal_review_feedback")
    op.drop_table("personal_review_feedback")
