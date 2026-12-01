"""Add the career dossier and saved document versions."""

import sqlalchemy as sa
from alembic import context, op

revision = "a6b3f4c9d321"
down_revision = "a6b2f4c9d321"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = (
        set() if context.is_offline_mode() else set(sa.inspect(op.get_bind()).get_table_names())
    )
    if "career_dossiers" not in tables:
        _create_dossiers()
    if "career_document_versions" not in tables:
        _create_versions()


def _create_dossiers() -> None:
    op.create_table(
        "career_dossiers",
        sa.Column("user_id", sa.String(128), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("basic_info", sa.JSON(), nullable=False),
        sa.Column("section_states", sa.JSON(), nullable=False),
        sa.Column("entries", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
    )


def _create_versions() -> None:
    op.create_table(
        "career_document_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(128), nullable=False),
        sa.Column("document_id", sa.String(36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("save_key", sa.String(36), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("dossier_revision", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("input_snapshot", sa.JSON(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.UniqueConstraint("user_id", "document_id", "version", name="uq_career_document_version"),
        sa.UniqueConstraint("user_id", "save_key", name="uq_career_document_save"),
    )
    op.create_index("ix_career_document_versions_user_id", "career_document_versions", ["user_id"])
    op.create_index(
        "ix_career_document_versions_document_id", "career_document_versions", ["document_id"],
    )


def downgrade() -> None:
    op.drop_table("career_document_versions")
    op.drop_table("career_dossiers")
