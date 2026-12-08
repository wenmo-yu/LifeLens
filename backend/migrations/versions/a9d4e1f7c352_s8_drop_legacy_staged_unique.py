"""C1: drop the legacy (job_id, source_key) unique constraint on staged messages.

The S8 identity migration created an unnamed UNIQUE(job_id, source_key) that
prevents two sessions in the same import job from carrying the same platform
message id. The convergence migration added scope_key but left the old
constraint in place, so upgraded databases still reject valid cross-session
duplicates. Rebuild the table with the ORM's exact target shape.
"""

import sqlalchemy as sa
from alembic import op

revision = "a9d4e1f7c352"
down_revision = "f3a7c9d2e614"
branch_labels = None
depends_on = None

_TARGET_COLUMNS = (
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("job_id", sa.String(36), sa.ForeignKey("chat_import_jobs.id"), nullable=False),
    sa.Column("user_id", sa.String(128), nullable=False),
    sa.Column("ordinal", sa.Integer(), nullable=False),
    sa.Column("session_key", sa.String(64), nullable=False),
    sa.Column("title", sa.String(200), nullable=False),
    sa.Column("kind", sa.String(16), nullable=False),
    sa.Column("platform", sa.String(32), nullable=False),
    sa.Column("sender", sa.String(200)),
    sa.Column("sender_name", sa.String(200)),
    sa.Column("occurred_at", sa.DateTime(timezone=True)),
    sa.Column("message_type", sa.String(16), nullable=False),
    sa.Column("text", sa.Text(), nullable=False),
    sa.Column("stable_id", sa.Boolean(), nullable=False),
    sa.Column("source_key", sa.String(64), nullable=False),
    sa.Column("content_hash", sa.String(64), nullable=False),
    sa.Column("external_id", sa.String(200)),
    sa.Column("reply_to", sa.String(200)),
    sa.Column("format", sa.String(32), nullable=False),
    sa.Column("format_version", sa.String(32), nullable=False),
    sa.Column("locator", sa.String(255), nullable=False),
    sa.Column("imported", sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column("scope_key", sa.String(160), nullable=False, server_default=""),
    sa.Column("conflict", sa.String(40)),
    sa.Column("hash_conflict", sa.Boolean(), nullable=False, server_default=sa.false()),
)


def upgrade() -> None:
    bind = op.get_bind()
    if "chat_import_staged_messages" not in set(sa.inspect(bind).get_table_names()):
        return
    uniques = sa.inspect(bind).get_unique_constraints("chat_import_staged_messages")
    legacy = any(
        sorted(c.get("column_names") or []) == ["job_id", "source_key"] for c in uniques
    )
    if not legacy:
        return
    # Recreate the table from an explicit target that omits the legacy unique.
    with op.batch_alter_table(
        "chat_import_staged_messages",
        copy_from=sa.Table(
            "chat_import_staged_messages", sa.MetaData(), *_TARGET_COLUMNS,
            sa.Index("ix_chat_import_staged_scope", "job_id", "scope_key", unique=True),
            sa.Index("ix_chat_import_staged_session", "job_id", "session_key", "ordinal"),
            sa.Index("ix_chat_import_staged_messages_job_id", "job_id"),
            sa.Index("ix_chat_import_staged_messages_user_id", "user_id"),
            sa.Index("ix_chat_import_staged_messages_imported", "imported"),
        ),
        recreate="always",
    ):
        pass
    # scope_key may be NULL on legacy rows; keep the scope unique index valid.
    op.execute(
        "UPDATE chat_import_staged_messages SET scope_key = "
        "COALESCE(scope_key, job_id || ':' || COALESCE(session_key, '') || ':' || "
        "COALESCE(source_key, '') || ':' || id) WHERE scope_key IS NULL OR scope_key = ''"
    )


def downgrade() -> None:
    """Best effort: re-add the legacy constraint on databases without duplicates."""
    bind = op.get_bind()
    if "chat_import_staged_messages" not in set(sa.inspect(bind).get_table_names()):
        return
    op.create_unique_constraint(
        "uq_chat_import_staged_job_source", "chat_import_staged_messages", ["job_id", "source_key"]
    )
