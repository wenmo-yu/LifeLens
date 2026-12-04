"""Effective-dated personal calendars and goal snapshots."""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "a38f7b9d2604"
down_revision = "f59a36c14d82"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    tables = set(sa.inspect(connection).get_table_names())
    if "personal_calendar_rules" not in tables:
        op.create_table(
            "personal_calendar_rules",
            sa.Column("user_id", sa.String(128), primary_key=True),
            sa.Column("effective_from", sa.Date(), primary_key=True),
            sa.Column("first_weekday", sa.Integer(), nullable=False),
            sa.Column("time_zone", sa.String(128), nullable=False),
        )
    if "personal_goal_versions" not in tables:
        op.create_table(
            "personal_goal_versions",
            sa.Column("goal_id", sa.String(36), primary_key=True),
            sa.Column("revision", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("known_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("snapshot", sa.JSON(), nullable=False),
        )
        op.create_index(
            "ix_personal_goal_versions_owner", "personal_goal_versions", ["user_id", "known_at"],
        )
    metadata = sa.MetaData()
    goals = sa.Table("personal_goals", metadata, autoload_with=connection)
    versions = sa.Table("personal_goal_versions", metadata, autoload_with=connection)
    # Only the current revision is known at migration time. Never backdate it.
    known_at = datetime.now(UTC)
    fields = ("id", "revision", "title", "domain", "priority", "success_criteria",
              "target_date", "status", "created_at")
    missing = sa.select(goals).where(
        goals.c.deleted_at.is_(None),
        ~sa.exists(sa.select(1).where(versions.c.goal_id == goals.c.id)),
    )
    for batch in connection.execute(missing).mappings().partitions(500):
        connection.execute(versions.insert(), [
            {
                "goal_id": row["id"], "revision": row["revision"], "user_id": row["user_id"],
                "known_at": known_at,
                "snapshot": {
                    field: row[field].isoformat() if field in {"target_date", "created_at"}
                    and row[field] is not None else row[field] for field in fields
                },
            }
            for row in batch
        ])


def downgrade() -> None:
    op.drop_table("personal_goal_versions")
    op.drop_table("personal_calendar_rules")
