"""Conversation archives with source edges and persistent analysis state."""

import sqlalchemy as sa
from alembic import op

revision = "70c12be81f02"
down_revision = "1c6e28a4fb53"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "chat_archive_batches" not in existing:
        op.create_table(
            "chat_archive_batches",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=128), nullable=False),
            sa.Column("request_key", sa.String(length=36), nullable=False),
            sa.Column("fingerprint", sa.String(length=64), nullable=False),
            sa.Column("account", sa.String(length=120), nullable=False),
            sa.Column("time_zone", sa.String(length=128), nullable=False),
            sa.Column("filenames", sa.JSON(), nullable=False),
            sa.Column("summary", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "request_key"),
        )
        op.create_index(
            op.f("ix_chat_archive_batches_user_id"),
            "chat_archive_batches",
            ["user_id"],
            unique=False,
        )
    if "chat_archive_sessions" not in existing:
        op.create_table(
            "chat_archive_sessions",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=128), nullable=False),
            sa.Column("account", sa.String(length=120), nullable=False),
            sa.Column("source_key", sa.String(length=64), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("kind", sa.String(length=16), nullable=False),
            sa.Column("platform", sa.String(length=32), nullable=False),
            sa.Column("participants", sa.JSON(), nullable=False),
            sa.Column("self_sender", sa.String(length=200), nullable=True),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "account", "source_key"),
        )
        op.create_index(
            op.f("ix_chat_archive_sessions_user_id"),
            "chat_archive_sessions",
            ["user_id"],
            unique=False,
        )
    if "chat_archive_messages" not in existing:
        op.create_table(
            "chat_archive_messages",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("source_key", sa.String(length=64), nullable=False),
            sa.Column("sender", sa.String(length=200), nullable=True),
            sa.Column("sender_name", sa.String(length=200), nullable=True),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("kind", sa.String(length=16), nullable=False),
            sa.Column("stable_id", sa.Boolean(), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("forgotten", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(
                ["session_id"],
                ["chat_archive_sessions.id"],
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("session_id", "source_key"),
        )
        op.create_index(
            "ix_chat_archive_message_window",
            "chat_archive_messages",
            ["session_id", "occurred_at", "id"],
            unique=False,
        )
        op.create_index(
            op.f("ix_chat_archive_messages_forgotten"),
            "chat_archive_messages",
            ["forgotten"],
            unique=False,
        )
    if "chat_archive_links" not in existing:
        op.create_table(
            "chat_archive_links",
            sa.Column("batch_id", sa.String(length=36), nullable=False),
            sa.Column("message_id", sa.String(length=36), nullable=False),
            sa.Column("locator", sa.String(length=255), nullable=False),
            sa.ForeignKeyConstraint(
                ["batch_id"],
                ["chat_archive_batches.id"],
            ),
            sa.ForeignKeyConstraint(
                ["message_id"],
                ["chat_archive_messages.id"],
            ),
            sa.PrimaryKeyConstraint("batch_id", "message_id"),
        )
        op.create_index(
            op.f("ix_chat_archive_links_message_id"),
            "chat_archive_links",
            ["message_id"],
            unique=False,
        )
    if "chat_analysis_runs" not in existing:
        op.create_table(
            "chat_analysis_runs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=128), nullable=False),
            sa.Column("token_id", sa.String(length=36), nullable=True),
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("request_key", sa.String(length=36), nullable=False),
            sa.Column("fingerprint", sa.String(length=64), nullable=False),
            sa.Column("target", sa.JSON(), nullable=False),
            sa.Column("selection", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("budget", sa.Integer(), nullable=False),
            sa.Column("charged", sa.Integer(), nullable=False),
            sa.Column("prompt_tokens", sa.Integer(), nullable=False),
            sa.Column("completion_tokens", sa.Integer(), nullable=False),
            sa.Column("unknown_usage", sa.Integer(), nullable=False),
            sa.Column("shard_count", sa.Integer(), nullable=False),
            sa.Column("error", sa.String(length=250), nullable=True),
            sa.ForeignKeyConstraint(
                ["session_id"],
                ["chat_archive_sessions.id"],
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "request_key"),
        )
        op.create_index(
            op.f("ix_chat_analysis_runs_session_id"),
            "chat_analysis_runs",
            ["session_id"],
            unique=False,
        )
        op.create_index(
            op.f("ix_chat_analysis_runs_status"), "chat_analysis_runs", ["status"], unique=False
        )
        op.create_index(
            op.f("ix_chat_analysis_runs_user_id"), "chat_analysis_runs", ["user_id"], unique=False
        )
    if "chat_analysis_shards" not in existing:
        op.create_table(
            "chat_analysis_shards",
            sa.Column("run_id", sa.String(length=36), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False),
            sa.Column("message_ids", sa.JSON(), nullable=False),
            sa.Column("reserve", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False),
            sa.Column("lease", sa.String(length=36), nullable=True),
            sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("error", sa.String(length=250), nullable=True),
            sa.ForeignKeyConstraint(
                ["run_id"],
                ["chat_analysis_runs.id"],
            ),
            sa.PrimaryKeyConstraint("run_id", "position"),
        )
        op.create_index(
            "ix_chat_analysis_queue",
            "chat_analysis_shards",
            ["run_id", "status", "position"],
            unique=False,
        )
    if "chat_insights" not in existing:
        op.create_table(
            "chat_insights",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=128), nullable=False),
            sa.Column("run_id", sa.String(length=36), nullable=False),
            sa.Column("identity", sa.String(length=64), nullable=False),
            sa.Column("kind", sa.String(length=24), nullable=False),
            sa.Column("topic_key", sa.String(length=64), nullable=True),
            sa.Column("stance", sa.String(length=12), nullable=True),
            sa.Column("statement", sa.Text(), nullable=False),
            sa.Column("limitation", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("claim_id", sa.String(length=36), nullable=True),
            sa.Column("targets", sa.JSON(), nullable=True),
            sa.Column("history", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["run_id"],
                ["chat_analysis_runs.id"],
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "identity"),
        )
        op.create_index(
            "ix_chat_insight_review",
            "chat_insights",
            ["user_id", "status", "created_at", "id"],
            unique=False,
        )
        op.create_index(op.f("ix_chat_insights_run_id"), "chat_insights", ["run_id"], unique=False)
        op.create_index(
            op.f("ix_chat_insights_topic_key"), "chat_insights", ["topic_key"], unique=False
        )
    if "chat_insight_citations" not in existing:
        op.create_table(
            "chat_insight_citations",
            sa.Column("insight_id", sa.String(length=36), nullable=False),
            sa.Column("message_id", sa.String(length=36), nullable=False),
            sa.Column("start", sa.Integer(), nullable=False),
            sa.Column("end", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(
                ["insight_id"],
                ["chat_insights.id"],
            ),
            sa.ForeignKeyConstraint(
                ["message_id"],
                ["chat_archive_messages.id"],
            ),
            sa.PrimaryKeyConstraint("insight_id", "message_id"),
        )
        op.create_index(
            op.f("ix_chat_insight_citations_message_id"),
            "chat_insight_citations",
            ["message_id"],
            unique=False,
        )


def downgrade() -> None:
    op.drop_table("chat_insight_citations")
    op.drop_table("chat_insights")
    op.drop_table("chat_analysis_shards")
    op.drop_table("chat_analysis_runs")
    op.drop_table("chat_archive_links")
    op.drop_table("chat_archive_messages")
    op.drop_table("chat_archive_sessions")
    op.drop_table("chat_archive_batches")
