"""Persist scheduling backoff and dispatch progress."""

import sqlalchemy as sa
from alembic import op

revision = "e3f4a5b6c7d8"
down_revision = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table, column, datatype in (
        ("agent_schedules", "retry_after", sa.Integer()),
        ("runtime_heartbeats", "last_scheduler_tick", sa.BigInteger()),
    ):
        if column not in {item["name"] for item in inspector.get_columns(table)}:
            op.add_column(table, sa.Column(column, datatype, nullable=True))


def downgrade() -> None:
    op.drop_column("runtime_heartbeats", "last_scheduler_tick")
    op.drop_column("agent_schedules", "retry_after")
