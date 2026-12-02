"""Add S4 reviews, artifacts and migration batches."""

import sqlalchemy as sa
from alembic import context, op

revision = "9b2c3d4e5f6a"
down_revision = "9a1b2c3d4e5f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = (
        set() if context.is_offline_mode() else set(sa.inspect(op.get_bind()).get_table_names())
    )
    if "personal_reviews" not in tables:
        op.create_table(
            "personal_reviews",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("period_type", sa.String(16), nullable=False),
            sa.Column("period_start", sa.Date(), nullable=False),
            sa.Column("period_end", sa.Date(), nullable=False),
            sa.Column("time_zone", sa.String(128), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("input_snapshot", sa.JSON(), nullable=False),
            sa.Column("summary", sa.JSON(), nullable=False),
            sa.Column("findings", sa.Text(), nullable=False),
            sa.Column("next_adjustment", sa.Text(), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_review_request"),
            sa.UniqueConstraint("user_id", "period_type", "period_start", "revision",
                                name="uq_personal_review_period_version"),
        )
        op.create_index("ix_personal_reviews_owner", "personal_reviews",
                        ["user_id", "period_type", "period_start"])
    if "personal_artifacts" not in tables:
        op.create_table(
            "personal_artifacts",
            sa.Column("version_id", sa.String(36), primary_key=True),
            sa.Column("id", sa.String(36), nullable=False),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("artifact_type", sa.String(48), nullable=False),
            sa.Column("title", sa.Text(), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("content", sa.JSON(), nullable=False),
            sa.Column("input_manifest", sa.JSON(), nullable=False),
            sa.Column("source_refs", sa.JSON(), nullable=False),
            sa.Column("privacy_scope", sa.String(32), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("user_id", "id", "version", name="uq_personal_artifact_version"),
        )
        op.create_index("ix_personal_artifacts_owner", "personal_artifacts",
                        ["user_id", "artifact_type", "deleted_at"])
    if "personal_migration_batches" not in tables:
        op.create_table(
            "personal_migration_batches",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("source_schema_version", sa.String(32), nullable=False),
            sa.Column("source_hash", sa.String(64), nullable=False),
            sa.Column("summary", sa.JSON(), nullable=False),
            sa.Column("mapping", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("user_id", "request_key", name="uq_personal_migration_request"),
        )
        op.create_index("ix_personal_migrations_owner", "personal_migration_batches",
                        ["user_id", "created_at"])


def downgrade() -> None:
    for name in ("personal_migration_batches", "personal_artifacts", "personal_reviews"):
        op.drop_table(name)
