"""Widen exact dependency/effect keys for compound source ids (K26).

Revision ID: q0a1b2c3d4e5
Revises: p9a1b2c3d4e5

Compound source ids such as ``<interview_id>:<question_id>`` exceed 64 chars;
PostgreSQL enforces VARCHAR length while SQLite did not. Keep the exact id
everywhere (no lossy truncation) by widening these three columns.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "q0a1b2c3d4e5"
down_revision = "p9a1b2c3d4e5"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("personal_dependencies"):
        with op.batch_alter_table("personal_dependencies") as batch:
            batch.alter_column(
                "parent_id", existing_type=sa.String(64), type_=sa.String(192),
                existing_nullable=False,
            )
            batch.alter_column(
                "child_id", existing_type=sa.String(64), type_=sa.String(192),
                existing_nullable=False,
            )
    if _has_table("finding_effects"):
        with op.batch_alter_table("finding_effects") as batch:
            batch.alter_column(
                "effect_key", existing_type=sa.String(64), type_=sa.String(192),
                existing_nullable=False,
            )


def downgrade() -> None:
    # Narrowing could truncate existing compound ids; keep widened columns.
    pass
