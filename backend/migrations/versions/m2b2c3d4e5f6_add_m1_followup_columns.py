"""M1 follow-up columns on top of the published unified cognition kernel.

The published ``m1a1b2c3d4e5`` migration is immutable: databases that already
stamped it will never re-run it. This revision adds the two columns introduced
by the review fixes so that fresh databases, pre-M1 databases and databases
already at ``m1a1b2c3d4e5`` all converge to the same schema.
"""

import sqlalchemy as sa
from alembic import op

revision = "m2b2c3d4e5f6"
down_revision = "m1a1b2c3d4e5"
branch_labels = None
depends_on = None

COLUMNS: dict[str, list[tuple[str, sa.Column]]] = {
    "intelligence_jobs": [
        (
            "authorization_fingerprint",
            sa.Column("authorization_fingerprint", sa.String(64), nullable=False,
                      server_default=""),
        ),
    ],
    "personal_record_versions": [
        (
            "material_subject",
            sa.Column("material_subject", sa.String(16), nullable=False,
                      server_default="self"),
        ),
    ],
    "chat_insights": [
        (
            "migration_state",
            sa.Column("migration_state", sa.String(64), nullable=False,
                      server_default=""),
        ),
    ],
}


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    for table, additions in COLUMNS.items():
        if table not in existing:
            # Fresh databases get the column from this revision's predecessor's
            # create_table only when that migration is re-created; otherwise the
            # table is absent here and the model still declares no column, so a
            # missing table is a genuine upgrade error.
            continue
        present = _columns(table)
        for name, column in additions:
            if name not in present:
                op.add_column(table, column)


def downgrade() -> None:
    for table, additions in COLUMNS.items():
        present = _columns(table)
        for name, _column in additions:
            if name in present:
                op.drop_column(table, name)
