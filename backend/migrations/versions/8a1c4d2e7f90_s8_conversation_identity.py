"""S8 durable import staging and reversible sender identity."""

import sqlalchemy as sa
from alembic import op

revision = "8a1c4d2e7f90"
down_revision = "70c12be81f02"
branch_labels = None
depends_on = None


def _has(table: str) -> bool:
    return table in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _has("chat_archive_sessions"):
        columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns(
            "chat_archive_sessions"
        )}
        if "identity_revision" not in columns:
            op.add_column(
                "chat_archive_sessions",
                sa.Column("identity_revision", sa.Integer(), nullable=False, server_default="0"),
            )
        if "account_id" not in columns:
            op.add_column(
                "chat_archive_sessions",
                sa.Column("account_id", sa.String(length=36), nullable=True),
            )
    if _has("chat_archive_messages"):
        columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns(
            "chat_archive_messages"
        )}
        for name, length in (
            ("external_id", 200),
            ("reply_to", 200),
            ("format", 32),
            ("format_version", 32),
        ):
            if name not in columns:
                op.add_column(
                    "chat_archive_messages",
                    sa.Column(name, sa.String(length=length), nullable=True),
                )
    if not _has("chat_import_jobs"):
        op.create_table(
            "chat_import_jobs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=128), nullable=False),
            sa.Column("request_key", sa.String(length=36), nullable=False),
            sa.Column("account", sa.String(length=120), nullable=False),
            sa.Column("time_zone", sa.String(length=128), nullable=False),
            sa.Column("source_hash", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("filenames", sa.JSON(), nullable=False),
            sa.Column("byte_count", sa.Integer(), nullable=False),
            sa.Column("message_count", sa.Integer(), nullable=False),
            sa.Column("cursor", sa.Integer(), nullable=False),
            sa.Column("error", sa.String(length=250), nullable=True),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "request_key"),
        )
        op.create_index(op.f("ix_chat_import_jobs_user_id"), "chat_import_jobs", ["user_id"])
        op.create_index(op.f("ix_chat_import_jobs_status"), "chat_import_jobs", ["status"])
    if not _has("chat_import_staged_messages"):
        op.create_table(
            "chat_import_staged_messages",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("job_id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=128), nullable=False),
            sa.Column("ordinal", sa.Integer(), nullable=False),
            sa.Column("session_key", sa.String(length=64), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("kind", sa.String(length=16), nullable=False),
            sa.Column("platform", sa.String(length=32), nullable=False),
            sa.Column("sender", sa.String(length=200), nullable=True),
            sa.Column("sender_name", sa.String(length=200), nullable=True),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("message_type", sa.String(length=16), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("stable_id", sa.Boolean(), nullable=False),
            sa.Column("source_key", sa.String(length=64), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("external_id", sa.String(length=200), nullable=True),
            sa.Column("reply_to", sa.String(length=200), nullable=True),
            sa.Column("format", sa.String(length=32), nullable=False),
            sa.Column("format_version", sa.String(length=32), nullable=False),
            sa.Column("locator", sa.String(length=255), nullable=False),
            sa.Column("imported", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["job_id"], ["chat_import_jobs.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("job_id", "source_key"),
        )
        op.create_index(
            op.f("ix_chat_import_staged_messages_job_id"),
            "chat_import_staged_messages",
            ["job_id"],
        )
        op.create_index(
            op.f("ix_chat_import_staged_messages_user_id"),
            "chat_import_staged_messages",
            ["user_id"],
        )
        op.create_index(
            op.f("ix_chat_import_staged_messages_imported"),
            "chat_import_staged_messages",
            ["imported"],
        )
        op.create_index(
            "ix_chat_import_staged_session",
            "chat_import_staged_messages",
            ["job_id", "session_key", "ordinal"],
        )


def downgrade() -> None:
    op.drop_table("chat_import_staged_messages")
    op.drop_table("chat_import_jobs")
