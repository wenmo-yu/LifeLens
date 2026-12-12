"""M4 convergence: explicit dependency provenance and evidence role (A4)."""

import sqlalchemy as sa
from alembic import op

revision = "m4a1b2c3d4e5"
down_revision = "m3a1b2c3d4e5"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    existing = _columns("personal_dependencies")
    if "provenance" not in existing:
        op.add_column(
            "personal_dependencies",
            sa.Column("provenance", sa.String(24), nullable=False, server_default="legacy_unknown"),
        )
        op.create_index(
            "ix_personal_dependency_provenance", "personal_dependencies", ["provenance"]
        )
    if "role" not in existing:
        # Existing edges predate explicit roles; they were uniformly supporting
        # inputs. Conservative classification only - never promote to confirmed.
        op.add_column(
            "personal_dependencies",
            sa.Column("role", sa.String(16), nullable=False, server_default="support"),
        )
    # B3: bind existing units to their job's current revision so re-authorised
    # jobs can detect stale units. Conservative: no unit is silently promoted.
    unit_cols = _columns("intelligence_units")
    if "authorized_revision" not in unit_cols:
        op.add_column(
            "intelligence_units",
            sa.Column("authorized_revision", sa.Integer, nullable=False, server_default="1"),
        )
    # B1: existing jobs are extraction jobs; conservative default preserves them.
    job_cols = _columns("intelligence_jobs")
    if "operation" not in job_cols:
        op.add_column(
            "intelligence_jobs",
            sa.Column("operation", sa.String(24), nullable=False, server_default="extraction"),
        )


def downgrade() -> None:
    existing = _columns("personal_dependencies")
    if "role" in existing:
        op.drop_column("personal_dependencies", "role")
    if "provenance" in existing:
        op.drop_index("ix_personal_dependency_provenance", "personal_dependencies")
        op.drop_column("personal_dependencies", "provenance")
    if "authorized_revision" in _columns("intelligence_units"):
        op.drop_column("intelligence_units", "authorized_revision")
    if "operation" in _columns("intelligence_jobs"):
        op.drop_column("intelligence_jobs", "operation")
