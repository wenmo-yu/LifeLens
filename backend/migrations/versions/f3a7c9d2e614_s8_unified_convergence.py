"""S8 unified convergence: identity, attempt ledger, dependencies and evidence versions."""

import sqlalchemy as sa
from alembic import op

revision = "f3a7c9d2e614"
down_revision = "c7e2f5a91b34"
branch_labels = None
depends_on = None

COLUMNS: dict[str, list[tuple[str, object, object]]] = {
    "chat_archive_batches": [("publication_state", sa.String(20), "published")],
    "chat_archive_sessions": [
        ("account_uuid", sa.String(64), None),
        ("source_generation", sa.Integer(), 1),
    ],
    "chat_archive_messages": [
        ("source_version", sa.String(64), None),
        ("subject", sa.String(16), "self"),
        ("account_id", sa.String(36), None),
    ],
    "chat_import_jobs": [
        ("manifest", sa.JSON(), "{}"),
        ("parser_version", sa.String(32), "chat-archive-v1"),
        ("source_title", sa.String(200), ""),
        ("conflict_report", sa.JSON(), "[]"),
        ("published_batch_id", sa.String(36), None),
    ],
    "chat_import_staged_messages": [
        ("scope_key", sa.String(160), None),
        ("conflict", sa.String(40), None),
        ("hash_conflict", sa.Boolean(), 0),
    ],
    "chat_analysis_jobs": [
        ("execution_status", sa.String(20), "queued"),
        ("review_status", sa.String(20), "none"),
        ("budget_status", sa.String(20), "available"),
        ("allowed_actions", sa.JSON(), "[]"),
        ("ledger", sa.JSON(), "{}"),
        ("manifest", sa.JSON(), "[]"),
        ("last_dispatched_at", sa.DateTime(timezone=True), None),
        ("source_generation", sa.Integer(), 1),
    ],
    "chat_analysis_job_sessions": [
        ("execution_status", sa.String(20), "queued"),
        ("review_status", sa.String(20), "none"),
        ("processed_messages", sa.Integer(), 0),
        ("excluded_reason", sa.String(120), None),
    ],
    "chat_analysis_coverage": [
        ("attempt_id", sa.String(36), None),
        ("receipt_hash", sa.String(64), None),
        ("receipt_at", sa.DateTime(timezone=True), None),
        ("receipt", sa.JSON(), None),
        ("source_generation", sa.Integer(), 1),
        ("legacy", sa.Boolean(), 0),
    ],
    "chat_insights": [
        ("statement_hash", sa.String(64), None),
        ("applicability", sa.String(20), "unknown"),
        ("valid_from", sa.Date(), None),
        ("valid_to", sa.Date(), None),
        ("claim_version", sa.Integer(), None),
        ("source_manifest_hash", sa.String(64), None),
        ("modality", sa.String(32), "self_report"),
        ("topic_id", sa.String(36), None),
        ("semantic_level", sa.String(20), "self_report"),
        ("confidence_band", sa.String(20), "unverified"),
    ],
    "chat_insight_citations": [
        ("source_version", sa.String(64), None),
        ("span_hash", sa.String(64), None),
        ("subject", sa.String(16), "self"),
    ],
}

TABLES = {
    "chat_source_accounts": (
        (
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("platform", sa.String(32), nullable=False),
            sa.Column("account_uuid", sa.String(64), nullable=False),
            sa.Column("display_name", sa.String(200), nullable=False),
            sa.Column("external_self_id", sa.String(200)),
            sa.Column("identity_revision", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        ),
        [sa.UniqueConstraint("user_id", "platform", "account_uuid")],
    ),
    "chat_participant_bindings": (
        (
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("account_uuid", sa.String(64)),
            sa.Column("scope_key", sa.String(160), nullable=False),
            sa.Column("raw_sender", sa.String(200), nullable=False),
            sa.Column("display_label", sa.String(200)),
            sa.Column("confirmed_as", sa.String(16), nullable=False, server_default="unknown"),
            sa.Column("binding_revision", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("confirmed_by", sa.String(64)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        ),
        [sa.UniqueConstraint("user_id", "scope_key", "raw_sender", "binding_revision")],
    ),
    "chat_analysis_attempts": (
        (
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("job_id", sa.String(36)),
            sa.Column("run_id", sa.String(36), nullable=False),
            sa.Column("shard_id", sa.Integer(), nullable=False),
            sa.Column("attempt_no", sa.Integer(), nullable=False),
            sa.Column("fence", sa.String(64), nullable=False),
            sa.Column("lease", sa.String(36)),
            sa.Column("payload_hash", sa.String(64), nullable=False),
            sa.Column("target_fingerprint", sa.String(64), nullable=False),
            sa.Column("reserved", sa.Integer(), nullable=False),
            sa.Column("actual_usage", sa.Integer()),
            sa.Column("usage_status", sa.String(20), nullable=False, server_default="unknown"),
            sa.Column("dispatch_state", sa.String(20), nullable=False, server_default="queued"),
            sa.Column("error_code", sa.String(80)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True)),
        ),
        [sa.UniqueConstraint("run_id", "shard_id", "attempt_no")],
    ),
    "chat_insight_topics": (
        (
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("topic_id", sa.String(36), nullable=False),
            sa.Column("label", sa.String(200), nullable=False),
            sa.Column("semantic_key", sa.String(120)),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        ),
        [sa.UniqueConstraint("user_id", "topic_id", "revision")],
    ),
    "chat_insight_topic_memberships": (
        (
            sa.Column("topic_id", sa.String(36), primary_key=True),
            sa.Column("insight_id", sa.String(36), primary_key=True),
            sa.Column("relation", sa.String(20), primary_key=True),
            sa.Column("confidence", sa.String(20), nullable=False, server_default="unverified"),
            sa.Column("review_state", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("revision", sa.Integer(), nullable=False),
        ),
        [],
    ),
    "personal_dependencies": (
        (
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("owner_id", sa.String(128), nullable=False),
            sa.Column("parent_kind", sa.String(32), nullable=False),
            sa.Column("parent_id", sa.String(64), nullable=False),
            sa.Column("parent_version", sa.String(64), nullable=False),
            sa.Column("child_kind", sa.String(32), nullable=False),
            sa.Column("child_id", sa.String(64), nullable=False),
            sa.Column("child_version", sa.String(64), nullable=False),
            sa.Column("edge_kind", sa.String(32), nullable=False),
            sa.Column("state", sa.String(20), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("invalidated_at", sa.DateTime(timezone=True)),
            sa.Column("reason", sa.String(200)),
        ),
        [sa.UniqueConstraint(
            "owner_id", "parent_kind", "parent_id", "parent_version",
            "child_kind", "child_id", "child_version", "edge_kind",
            name="uq_personal_dependency_edge",
        )],
    ),
    "personal_import_message_sources": (
        (
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("owner_id", sa.String(128), nullable=False),
            sa.Column("message_id", sa.String(36), nullable=False),
            sa.Column("batch_id", sa.String(36), nullable=False),
            sa.Column("identity", sa.String(128), nullable=False),
            sa.Column("content_version", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        ),
        [sa.UniqueConstraint("owner_id", "message_id", "batch_id", "identity")],
    ),
}


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for table, definitions in COLUMNS.items():
        if table not in existing:
            continue
        columns = {column["name"] for column in sa.inspect(bind).get_columns(table)}
        for name, column_type, default in definitions:
            if name in columns:
                continue
            nullable = default is None
            op.add_column(
                table,
                sa.Column(name, column_type, nullable=nullable,
                          server_default=None if nullable else str(default)),
            )
    if "chat_import_staged_messages" in existing:
        op.execute(
            "UPDATE chat_import_staged_messages SET scope_key = "
            "job_id || ':' || COALESCE(session_key, '') || ':' || "
            "COALESCE(source_key, '') || ':' || id WHERE scope_key IS NULL"
        )
        op.create_index(
            "ix_chat_import_staged_scope", "chat_import_staged_messages",
            ["job_id", "scope_key"], unique=True,
        )
    for table, (columns, constraints) in TABLES.items():
        if table in existing:
            continue
        op.create_table(table, *columns, *constraints)


def downgrade() -> None:
    for table in reversed(list(TABLES)):
        op.drop_table(table, checkfirst=True)
