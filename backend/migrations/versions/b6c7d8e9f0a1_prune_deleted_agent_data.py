"""Honor existing account and evidence deletion markers for Agent data."""

from alembic import op
from sqlalchemy import delete, select

from app.models.run import RunScope
from app.runtime.agent.privacy import account_rows, evidence_redactions

revision = "b6c7d8e9f0a1"
down_revision = "a4b5c6d7e8f9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    deleted = set(connection.scalars(select(RunScope.user_id).where(
        RunScope.key == "account_deleted", RunScope.generation > 0,
    )))
    for user_id in sorted(deleted):
        for record, owned in account_rows(user_id):
            connection.execute(delete(record).where(owned))
    epochs = connection.execute(select(RunScope.user_id, RunScope.generation).where(
        RunScope.key == "deletion", RunScope.generation > 0,
    )).all()
    for user_id, generation in epochs:
        if user_id not in deleted:
            for statement in evidence_redactions(user_id, generation):
                connection.execute(statement)


def downgrade() -> None:
    # A version rollback cannot restore content users already chose to delete.
    pass
