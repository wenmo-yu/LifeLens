"""Add nullable field-level text provenance to goals, decisions and plans (K12).

Only machine-generated text fields need per-field source tracking so privacy
erasure can clear copied descriptions without string matching. Legacy rows stay
NULL: their generated text is not silently erased or assumed independent.

Revision ID: r1a1b2c3d4e5
Revises: q0a1b2c3d4e5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "r1a1b2c3d4e5"
down_revision = "q0a1b2c3d4e5"
branch_labels = None
depends_on = None

_TABLES = ("personal_goals", "personal_decisions", "personal_plans")


def _has_table(table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table in _TABLES:
        if not _has_table(table):
            continue
        with op.batch_alter_table(table) as batch:
            if "field_provenance" not in _columns(table):
                batch.add_column(sa.Column("field_provenance", sa.JSON(), nullable=True))


def downgrade() -> None:
    for table in _TABLES:
        if not _has_table(table) or "field_provenance" not in _columns(table):
            continue
        with op.batch_alter_table(table) as batch:
            batch.drop_column("field_provenance")
