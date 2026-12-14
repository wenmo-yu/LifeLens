"""Freeze the complete outbound contract on units and attempts (D1/D3).

Adds the two per-unit digests (evidence view + full contract), the real budget
ceiling, and the attempt's original reserved upper bound. All columns are
nullable so existing in-flight jobs remain readable; such jobs are treated as
"needs re-authorisation" rather than silently dispatched under the old grant.

Revision ID: n7a1b2c3d4e5
Revises: m6a1b2c3d4e5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "n7a1b2c3d4e5"
down_revision = "m6a1b2c3d4e5"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    with op.batch_alter_table("intelligence_units") as batch:
        existing = _columns("intelligence_units")
        if "reserve_upper_bound" not in existing:
            batch.add_column(sa.Column("reserve_upper_bound", sa.Integer(), nullable=True))
        if "evidence_digest" not in existing:
            batch.add_column(sa.Column("evidence_digest", sa.String(64), nullable=True))
        if "outbound_digest" not in existing:
            batch.add_column(sa.Column("outbound_digest", sa.String(64), nullable=True))
        if "input_upper_bound" not in existing:
            batch.add_column(sa.Column("input_upper_bound", sa.Integer(), nullable=True))
        if "output_upper_bound" not in existing:
            batch.add_column(sa.Column("output_upper_bound", sa.Integer(), nullable=True))
    with op.batch_alter_table("intelligence_attempts") as batch:
        if "reserved_upper_bound" not in _columns("intelligence_attempts"):
            batch.add_column(sa.Column("reserved_upper_bound", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("intelligence_attempts") as batch:
        if "reserved_upper_bound" in _columns("intelligence_attempts"):
            batch.drop_column("reserved_upper_bound")
    with op.batch_alter_table("intelligence_units") as batch:
        existing = _columns("intelligence_units")
        for column in (
            "output_upper_bound", "input_upper_bound",
            "outbound_digest", "evidence_digest", "reserve_upper_bound",
        ):
            if column in existing:
                batch.drop_column(column)
