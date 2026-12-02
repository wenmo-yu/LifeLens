"""Add S2 personal imports and temporal claims."""

import sqlalchemy as sa
from alembic import context, op

revision = "f1a2b3c4d5e6"
down_revision = "c8d7e6f5a301"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = (
        set() if context.is_offline_mode() else set(sa.inspect(op.get_bind()).get_table_names())
    )
    if "personal_import_batches" not in tables:
        op.create_table(
            "personal_import_batches",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("source_hash", sa.String(64), nullable=False),
            sa.Column("filename", sa.String(255), nullable=False),
            sa.Column("source_format", sa.String(32), nullable=False),
            sa.Column("summary", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_import_request"),
        )
        op.create_index("ix_personal_import_owner", "personal_import_batches",
                        ["user_id", "deleted_at", "created_at"])
    if "personal_import_messages" not in tables:
        op.create_table(
            "personal_import_messages",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("batch_id", sa.String(36),
                      sa.ForeignKey("personal_import_batches.id"), nullable=False),
            sa.Column("identity", sa.String(128), nullable=False),
            sa.Column("content_version", sa.String(64), nullable=False),
            sa.Column("message_id", sa.String(128)),
            sa.Column("parent_id", sa.String(128)),
            sa.Column("role", sa.String(32), nullable=False),
            sa.Column("branch", sa.String(128), nullable=False),
            sa.Column("occurred_at", sa.DateTime(timezone=True)),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("primary_branch", sa.Boolean(), nullable=False, default=False),
            sa.UniqueConstraint("user_id", "identity", "content_version",
                                name="uq_personal_import_identity"),
        )
        op.create_index("ix_personal_import_messages_batch", "personal_import_messages",
                        ["batch_id", "identity"])
    if "personal_claims" not in tables:
        op.create_table(
            "personal_claims",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("subject_key", sa.String(120), nullable=False),
            sa.Column("kind", sa.String(32), nullable=False),
            sa.Column("privacy_scope", sa.String(32), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_claim_request"),
        )
        op.create_index("ix_personal_claims_owner", "personal_claims",
                        ["user_id", "deleted_at", "subject_key"])
    if "personal_claim_versions" not in tables:
        op.create_table(
            "personal_claim_versions",
            sa.Column("claim_id", sa.String(36),
                      sa.ForeignKey("personal_claims.id"), primary_key=True),
            sa.Column("revision", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("subject_key", sa.String(120), nullable=False),
            sa.Column("value", sa.JSON(), nullable=False),
            sa.Column("valid_from", sa.Date()),
            sa.Column("valid_to", sa.Date()),
            sa.Column("date_precision", sa.String(16), nullable=False),
            sa.Column("known_from", sa.DateTime(timezone=True), nullable=False),
            sa.Column("known_to", sa.DateTime(timezone=True)),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("approval_status", sa.String(32), nullable=False),
            sa.Column("source_refs", sa.JSON(), nullable=False),
            sa.Column("supersedes_id", sa.String(36)),
            sa.Column("context_excerpt", sa.Text(), nullable=False),
            sa.UniqueConstraint("claim_id", "revision", name="uq_personal_claim_version"),
        )
        op.create_index("ix_personal_claim_versions_time", "personal_claim_versions",
                        ["user_id", "subject_key", "known_from", "known_to"])


def downgrade() -> None:
    op.drop_index("ix_personal_claim_versions_time", table_name="personal_claim_versions")
    op.drop_table("personal_claim_versions")
    op.drop_index("ix_personal_claims_owner", table_name="personal_claims")
    op.drop_table("personal_claims")
    op.drop_index("ix_personal_import_messages_batch", table_name="personal_import_messages")
    op.drop_table("personal_import_messages")
    op.drop_index("ix_personal_import_owner", table_name="personal_import_batches")
    op.drop_table("personal_import_batches")
