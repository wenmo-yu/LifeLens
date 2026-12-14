"""Persist server-assigned provenance on Claim and Finding versions (K06/K07).

Provenance used to be inferred from mutable edges / source-ref strings. It is now
a property of the object itself. Columns are nullable so every existing row stays
valid and is treated as ``legacy_unknown`` (compatibility) until a migration
classifies it; new writers always set an explicit value.
"""

import sqlalchemy as sa
from alembic import op

revision = "m6a1b2c3d4e5"
down_revision = "m5a1b2c3d4e5"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    with op.batch_alter_table("personal_claim_versions") as batch:
        if "provenance" not in _columns("personal_claim_versions"):
            batch.add_column(sa.Column("provenance", sa.String(24), nullable=True))
    with op.batch_alter_table("personal_finding_versions") as batch:
        if "provenance" not in _columns("personal_finding_versions"):
            batch.add_column(sa.Column("provenance", sa.String(24), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("personal_claim_versions") as batch:
        if "provenance" in _columns("personal_claim_versions"):
            batch.drop_column("provenance")
    with op.batch_alter_table("personal_finding_versions") as batch:
        if "provenance" in _columns("personal_finding_versions"):
            batch.drop_column("provenance")
