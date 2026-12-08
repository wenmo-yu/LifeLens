"""S8 multi-session analysis jobs, coverage receipts and run-insight relations."""

import sqlalchemy as sa
from alembic import op

revision = "b4d9e6f1a072"
down_revision = "8a1c4d2e7f90"
branch_labels = None
depends_on = None


def _has(table: str) -> bool:
    return table in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _has("chat_analysis_runs"):
        columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("chat_analysis_runs")}
        if "job_id" not in columns:
            op.add_column(
                "chat_analysis_runs", sa.Column("job_id", sa.String(length=36), nullable=True)
            )
            op.create_index(op.f("ix_chat_analysis_runs_job_id"), "chat_analysis_runs", ["job_id"])
    if _has("chat_analysis_shards"):
        columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("chat_analysis_shards")}
        if "stage" not in columns:
            op.add_column(
                "chat_analysis_shards",
                sa.Column("stage", sa.String(length=16), nullable=False, server_default="extract"),
            )
        if "payload_hash" not in columns:
            op.add_column(
                "chat_analysis_shards",
                sa.Column("payload_hash", sa.String(length=64), nullable=True),
            )
    if not _has("chat_analysis_jobs"):
        op.create_table(
            "chat_analysis_jobs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=128), nullable=False),
            sa.Column("request_key", sa.String(length=36), nullable=False),
            sa.Column("selection", sa.JSON(), nullable=False),
            sa.Column("fingerprint", sa.String(length=64), nullable=False),
            sa.Column("target", sa.JSON(), nullable=False),
            sa.Column("policy_version", sa.String(length=32), nullable=False),
            sa.Column("purpose", sa.String(length=64), nullable=False),
            sa.Column("token_id", sa.String(length=36), nullable=True),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("total_budget", sa.Integer(), nullable=False),
            sa.Column("reserved", sa.Integer(), nullable=False),
            sa.Column("charged", sa.Integer(), nullable=False),
            sa.Column("usage_unknown", sa.Integer(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "request_key"),
        )
        op.create_index(op.f("ix_chat_analysis_jobs_user_id"), "chat_analysis_jobs", ["user_id"])
        op.create_index(op.f("ix_chat_analysis_jobs_status"), "chat_analysis_jobs", ["status"])
    if not _has("chat_analysis_job_sessions"):
        op.create_table(
            "chat_analysis_job_sessions",
            sa.Column("job_id", sa.String(length=36), nullable=False),
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("child_run_id", sa.String(length=36), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("identity_revision", sa.Integer(), nullable=False),
            sa.Column("counts", sa.JSON(), nullable=False),
            sa.Column("allocation", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["job_id"], ["chat_analysis_jobs.id"]),
            sa.ForeignKeyConstraint(["session_id"], ["chat_archive_sessions.id"]),
            sa.PrimaryKeyConstraint("job_id", "session_id"),
        )
        op.create_index(
            op.f("ix_chat_analysis_job_sessions_session_id"),
            "chat_analysis_job_sessions",
            ["session_id"],
        )
    if not _has("chat_analysis_coverage"):
        op.create_table(
            "chat_analysis_coverage",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=128), nullable=False),
            sa.Column("coverage_key", sa.String(length=64), nullable=False),
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("message_id", sa.String(length=36), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("identity_revision", sa.Integer(), nullable=False),
            sa.Column("analysis_type", sa.String(length=24), nullable=False),
            sa.Column("policy_version", sa.String(length=32), nullable=False),
            sa.Column("model_identity", sa.String(length=120), nullable=False),
            sa.Column("context_hash", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("run_id", sa.String(length=36), nullable=False),
            sa.Column("shard_id", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("coverage_key"),
        )
        for name in ("user_id", "session_id", "message_id", "status", "run_id"):
            op.create_index(
                op.f(f"ix_chat_analysis_coverage_{name}"), "chat_analysis_coverage", [name]
            )
    if not _has("chat_analysis_run_insights"):
        op.create_table(
            "chat_analysis_run_insights",
            sa.Column("run_id", sa.String(length=36), nullable=False),
            sa.Column("insight_id", sa.String(length=36), nullable=False),
            sa.Column("effect", sa.String(length=24), nullable=False),
            sa.Column("insight_revision", sa.Integer(), nullable=False),
            sa.Column("review_needed", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["insight_id"], ["chat_insights.id"]),
            sa.ForeignKeyConstraint(["run_id"], ["chat_analysis_runs.id"]),
            sa.PrimaryKeyConstraint("run_id", "insight_id"),
        )
        op.create_index(
            op.f("ix_chat_analysis_run_insights_run_id"), "chat_analysis_run_insights", ["run_id"]
        )
        op.create_index(
            op.f("ix_chat_analysis_run_insights_insight_id"),
            "chat_analysis_run_insights",
            ["insight_id"],
        )


def downgrade() -> None:
    op.drop_table("chat_analysis_run_insights")
    op.drop_table("chat_analysis_coverage")
    op.drop_table("chat_analysis_job_sessions")
    op.drop_table("chat_analysis_jobs")
