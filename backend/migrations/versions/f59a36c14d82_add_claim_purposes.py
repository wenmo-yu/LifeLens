"""Store user-selected purposes on personal claims."""

import sqlalchemy as sa
from alembic import op

revision = "f59a36c14d82"
down_revision = "e4a81c3bd067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("personal_claims")}
    if "allowed_purposes" not in columns:
        op.add_column("personal_claims", sa.Column("allowed_purposes", sa.JSON(none_as_null=True)))


def downgrade() -> None:
    op.drop_column("personal_claims", "allowed_purposes")
