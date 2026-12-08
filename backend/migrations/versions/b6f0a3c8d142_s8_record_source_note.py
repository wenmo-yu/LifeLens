"""C5/D06: persist the quick-capture source note on record versions."""

import sqlalchemy as sa
from alembic import op

revision = "b6f0a3c8d142"
down_revision = "a9d4e1f7c352"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("personal_record_versions")}
    if "source_note" not in columns:
        op.add_column(
            "personal_record_versions",
            sa.Column("source_note", sa.String(120), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("personal_record_versions", "source_note")
