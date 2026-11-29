"""Add MCP launch spec to connector admission records.

Revision chain: c1d2e3f4a5b6 -> this revision. Additive only: an existing
connector keeps `launch_command = NULL`, which means "admitted but no executor"
and therefore still fails closed with `execution_unavailable`.
"""

import sqlalchemy as sa
from alembic import op

revision = "d2e3f4a5b6c7"
down_revision = "c1d2e3f4a5b6"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(table):
        return set()
    return {column["name"] for column in inspector.get_columns(table)}


def upgrade() -> None:
    existing = _columns("agent_mcp_connectors")
    if not existing:
        return
    if "launch_command" not in existing:
        op.add_column(
            "agent_mcp_connectors", sa.Column("launch_command", sa.JSON(), nullable=True)
        )
    if "launch_cwd" not in existing:
        op.add_column(
            "agent_mcp_connectors", sa.Column("launch_cwd", sa.String(512), nullable=True)
        )


def downgrade() -> None:
    existing = _columns("agent_mcp_connectors")
    if "launch_cwd" in existing:
        op.drop_column("agent_mcp_connectors", "launch_cwd")
    if "launch_command" in existing:
        op.drop_column("agent_mcp_connectors", "launch_command")
