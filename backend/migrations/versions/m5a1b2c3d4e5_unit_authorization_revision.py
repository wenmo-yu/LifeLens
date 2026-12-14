"""Task lifecycle: unit identity includes its authorisation revision.

A re-authorised job rebuilds its unit set with positions starting at 0, so the
old (job_id, position) unique key rejected the new set. This migration drops
that key and recreates it over (job_id, authorized_revision, position).
"""

import sqlalchemy as sa
from alembic import op

revision = "m5a1b2c3d4e5"
down_revision = "m4a1b2c3d4e5"
branch_labels = None
depends_on = None


def _constraint_names(table: str) -> set[str]:
    bind = op.get_bind()
    return {
        item["name"]
        for item in sa.inspect(bind).get_unique_constraints(table)
        if item.get("name")
    }


def upgrade() -> None:
    # SQLite cannot ALTER a UNIQUE constraint; batch mode recreates the table.
    with op.batch_alter_table("intelligence_units") as batch:
        names = _constraint_names("intelligence_units")
        if "uq_intelligence_unit_position" in names:
            batch.drop_constraint("uq_intelligence_unit_position", type_="unique")
        columns = {
            c["name"] for c in sa.inspect(op.get_bind()).get_columns("intelligence_units")
        }
        if "authorized_revision" not in columns:
            batch.add_column(
                sa.Column("authorized_revision", sa.Integer(), nullable=False, server_default="1")
            )
        batch.create_unique_constraint(
            "uq_intelligence_unit_position",
            ["job_id", "authorized_revision", "position"],
        )


def downgrade() -> None:
    with op.batch_alter_table("intelligence_units") as batch:
        names = _constraint_names("intelligence_units")
        if "uq_intelligence_unit_position" in names:
            batch.drop_constraint("uq_intelligence_unit_position", type_="unique")
        batch.create_unique_constraint(
            "uq_intelligence_unit_position", ["job_id", "position"]
        )
