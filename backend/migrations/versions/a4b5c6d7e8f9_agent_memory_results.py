"""Store session memory, tool results and nested delegation links."""

import sqlalchemy as sa
from alembic import op

revision = "a4b5c6d7e8f9"
down_revision = "e3f4a5b6c7d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "context_memory" not in {c["name"] for c in inspector.get_columns("agent_sessions")}:
        op.add_column("agent_sessions", sa.Column("context_memory", sa.JSON()))
    if "owner_task_id" not in {c["name"] for c in inspector.get_columns("agent_tasks")}:
        op.add_column("agent_tasks", sa.Column("owner_task_id", sa.String(36)))
        op.create_index("ix_agent_tasks_owner_task_id", "agent_tasks", ["owner_task_id"])
    if not inspector.has_table("agent_tool_results"):
        op.create_table(
            "agent_tool_results",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("session_id", sa.String(36), nullable=False),
            sa.Column("run_id", sa.String(36), nullable=False),
            sa.Column("input_epoch", sa.Integer(), nullable=False),
            sa.Column("tool", sa.String(64), nullable=False),
            sa.Column("data", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_agent_tool_results_user_id", "agent_tool_results", ["user_id"])


def downgrade() -> None:
    op.drop_table("agent_tool_results")
    op.drop_index("ix_agent_tasks_owner_task_id", table_name="agent_tasks")
    op.drop_column("agent_tasks", "owner_task_id")
    op.drop_column("agent_sessions", "context_memory")
