"""Add private personal records and their revisions."""

import sqlalchemy as sa
from alembic import context, op

revision = "b7c6e5d4a301"
down_revision = "a6b5f4c9d321"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = (
        set() if context.is_offline_mode() else set(sa.inspect(op.get_bind()).get_table_names())
    )
    if "personal_records" not in tables:
        op.create_table(
            "personal_records",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("request_hash", sa.String(64)),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_record_request"),
        )
        op.create_index(
            "ix_personal_records_owner_order",
            "personal_records",
            ["user_id", "deleted_at", "recorded_at", "id"],
        )
    if "personal_record_versions" not in tables:
        op.create_table(
            "personal_record_versions",
            sa.Column(
                "record_id",
                sa.String(36),
                sa.ForeignKey("personal_records.id"),
                primary_key=True,
            ),
            sa.Column("revision", sa.Integer(), primary_key=True),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("event_date", sa.Date()),
        )


def downgrade() -> None:
    op.drop_table("personal_record_versions")
    op.drop_table("personal_records")
