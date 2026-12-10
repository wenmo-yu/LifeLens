"""M1 unified cognition kernel: findings, citations, effects, decisions and jobs.

New tables only; no existing table is altered. Each create is guarded so the
migration is safe to re-run against an already-upgraded database.
"""

import sqlalchemy as sa
from alembic import op

revision = "m1a1b2c3d4e5"
down_revision = "b6f0a3c8d142"
branch_labels = None
depends_on = None

TABLES = (
    "personal_findings",
    "personal_finding_versions",
    "finding_citations",
    "finding_effects",
    "finding_decisions",
    "personal_topics",
    "topic_memberships",
    "intelligence_jobs",
    "intelligence_units",
    "intelligence_attempts",
    "intelligence_coverage",
)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _idx(table: str, name: str, columns: list[str]) -> None:
    op.create_index(name, table, columns)


def upgrade() -> None:
    existing = _tables()

    # Follow-up columns needed by the corrected kernel semantics. Guarded so a
    # database that already ran the initial M1 migration upgrades in place.
    insp = sa.inspect(op.get_bind())
    job_cols = (
        {c["name"] for c in insp.get_columns("intelligence_jobs")}
        if "intelligence_jobs" in existing else set()
    )
    if "intelligence_jobs" in existing and "authorization_fingerprint" not in job_cols:
        op.add_column(
            "intelligence_jobs",
            sa.Column("authorization_fingerprint", sa.String(64), nullable=False,
                      server_default=""),
        )
    rec_cols = {c["name"] for c in insp.get_columns("personal_record_versions")}
    if "material_subject" not in rec_cols:
        op.add_column(
            "personal_record_versions",
            sa.Column("material_subject", sa.String(16), nullable=False,
                      server_default="self"),
        )

    if "personal_findings" not in existing:
        op.create_table(
            "personal_findings",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("identity_key", sa.String(64), nullable=False),
            sa.Column("kind", sa.String(24), nullable=False, server_default="atomic"),
            sa.Column("current_revision", sa.Integer, nullable=False, server_default="1"),
            sa.Column("status", sa.String(24), nullable=False, server_default="needs_review"),
            sa.Column("claim_id", sa.String(36), nullable=True),
            sa.Column("legacy_state", sa.String(32), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint(
                "user_id", "identity_key", name="uq_personal_finding_identity"
            ),
        )
        _idx("personal_findings", "ix_personal_findings_user_id", ["user_id"])
        _idx("personal_findings", "ix_personal_findings_claim_id", ["claim_id"])
        _idx(
            "personal_findings", "ix_personal_finding_review",
            ["user_id", "status", "updated_at", "id"],
        )

    if "personal_finding_versions" not in existing:
        fk = sa.ForeignKey("personal_findings.id")
        op.create_table(
            "personal_finding_versions",
            sa.Column("finding_id", sa.String(36), fk, primary_key=True),
            sa.Column("revision", sa.Integer, primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("statement", sa.Text, nullable=False),
            sa.Column("category", sa.String(32), nullable=False, server_default="self_report"),
            sa.Column("modality", sa.String(32), nullable=False, server_default="assertion"),
            sa.Column("stance", sa.String(16), nullable=True),
            sa.Column("topic_id", sa.String(36), nullable=True),
            sa.Column("scene_scope", sa.String(120), nullable=True),
            sa.Column("observed_from", sa.DateTime(timezone=True), nullable=True),
            sa.Column("observed_to", sa.DateTime(timezone=True), nullable=True),
            sa.Column("date_precision", sa.String(16), nullable=False, server_default="unknown"),
            sa.Column("applicability", sa.String(20), nullable=False, server_default="unknown"),
            sa.Column("valid_from", sa.Date, nullable=True),
            sa.Column("valid_to", sa.Date, nullable=True),
            sa.Column("known_from", sa.DateTime(timezone=True), nullable=False),
            sa.Column("known_to", sa.DateTime(timezone=True), nullable=True),
            sa.Column("limitation", sa.Text, nullable=True),
            sa.Column("evidence_revision", sa.Integer, nullable=False, server_default="1"),
            sa.Column("manifest_hash", sa.String(64), nullable=True),
            sa.Column("pipeline_version", sa.String(32), nullable=True),
            sa.Column(
                "quality_state", sa.String(20), nullable=False, server_default="experimental"
            ),
            sa.Column(
                "status_snapshot", sa.String(24), nullable=False, server_default="needs_review"
            ),
            sa.Column("statement_hash", sa.String(64), nullable=False),
            sa.Column("rejected", sa.Boolean, nullable=False, server_default=sa.false()),
            sa.UniqueConstraint(
                "finding_id", "revision", name="uq_personal_finding_version"
            ),
            sa.CheckConstraint("revision >= 1", name="ck_personal_finding_revision"),
        )
        _idx("personal_finding_versions", "ix_personal_finding_versions_finding_id", ["finding_id"])
        _idx("personal_finding_versions", "ix_personal_finding_versions_user_id", ["user_id"])
        _idx("personal_finding_versions", "ix_personal_finding_versions_topic_id", ["topic_id"])
        _idx("personal_finding_versions", "ix_personal_finding_current", ["finding_id", "known_to"])

    if "finding_citations" not in existing:
        op.create_table(
            "finding_citations",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("finding_id", sa.String(36), nullable=False),
            sa.Column("finding_revision", sa.Integer, nullable=False),
            sa.Column("source_kind", sa.String(32), nullable=False),
            sa.Column("source_id", sa.String(192), nullable=False),
            sa.Column("source_version", sa.String(64), nullable=False),
            sa.Column("origin_hint", sa.String(192), nullable=True),
            sa.Column("span_start", sa.Integer, nullable=False),
            sa.Column("span_end", sa.Integer, nullable=False),
            sa.Column("span_hash", sa.String(64), nullable=False),
            sa.Column("subject", sa.String(16), nullable=False, server_default="self"),
            sa.Column("role", sa.String(16), nullable=False, server_default="support"),
            sa.Column("identity_revision", sa.Integer, nullable=True),
            sa.Column("observed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("ref_key", sa.String(64), nullable=False),
            sa.Column("state", sa.String(16), nullable=False, server_default="active"),
            sa.UniqueConstraint(
                "finding_id", "finding_revision", "ref_key", name="uq_finding_citation"
            ),
            sa.CheckConstraint("span_start >= 0", name="ck_finding_span_start"),
            sa.CheckConstraint("span_end > span_start", name="ck_finding_span_end"),
        )
        _idx("finding_citations", "ix_finding_citations_user_id", ["user_id"])
        _idx("finding_citations", "ix_finding_citations_finding_id", ["finding_id"])
        _idx(
            "finding_citations", "ix_finding_citation_source",
            ["user_id", "source_kind", "source_id", "source_version"],
        )

    if "finding_effects" not in existing:
        op.create_table(
            "finding_effects",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("job_id", sa.String(36), nullable=True),
            sa.Column("unit_id", sa.String(36), nullable=True),
            sa.Column("stage", sa.String(16), nullable=False, server_default="extract"),
            sa.Column("attempt_id", sa.String(36), nullable=True),
            sa.Column("finding_id", sa.String(36), nullable=True),
            sa.Column("finding_revision", sa.Integer, nullable=True),
            sa.Column("effect_key", sa.String(64), nullable=False),
            sa.Column("effect", sa.String(24), nullable=False),
            sa.Column("reason_code", sa.String(80), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "effect_key", name="uq_finding_effect"),
        )
        for column in ("user_id", "job_id", "unit_id", "attempt_id", "finding_id"):
            op.create_index(f"ix_finding_effects_{column}", "finding_effects", [column])

    if "finding_decisions" not in existing:
        op.create_table(
            "finding_decisions",
            sa.Column("user_id", sa.String(128), primary_key=True),
            sa.Column("request_key", sa.String(36), primary_key=True),
            sa.Column("finding_id", sa.String(36), nullable=False),
            sa.Column("input_revision", sa.Integer, nullable=False),
            sa.Column("input_digest", sa.String(64), nullable=False),
            sa.Column("decision", sa.String(16), nullable=False),
            sa.Column("result_finding_revision", sa.Integer, nullable=True),
            sa.Column("result_claim_id", sa.String(36), nullable=True),
            sa.Column("result_claim_version", sa.Integer, nullable=True),
            sa.Column("receipt_state", sa.String(16), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "request_key", name="uq_finding_decision"),
        )
        _idx("finding_decisions", "ix_finding_decisions_finding_id", ["finding_id"])

    if "personal_topics" not in existing:
        op.create_table(
            "personal_topics",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("topic_id", sa.String(36), nullable=False),
            sa.Column("label", sa.String(200), nullable=False),
            sa.Column("aliases", sa.JSON, nullable=False, server_default="[]"),
            sa.Column("semantic_key", sa.String(120), nullable=True),
            sa.Column("revision", sa.Integer, nullable=False, server_default="1"),
            sa.Column("status", sa.String(16), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "topic_id", "revision", name="uq_personal_topic"),
        )
        _idx("personal_topics", "ix_personal_topics_user_id", ["user_id"])

    if "topic_memberships" not in existing:
        op.create_table(
            "topic_memberships",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("topic_id", sa.String(36), nullable=False),
            sa.Column("finding_id", sa.String(36), nullable=False),
            sa.Column("finding_revision", sa.Integer, nullable=False),
            sa.Column("relation", sa.String(16), nullable=False, server_default="support"),
            sa.Column("stance", sa.String(16), nullable=True),
            sa.Column("review_state", sa.String(16), nullable=False, server_default="pending"),
            sa.Column("revision", sa.Integer, nullable=False, server_default="1"),
            sa.UniqueConstraint(
                "topic_id", "finding_id", "finding_revision", "relation", "revision",
                name="uq_topic_membership",
            ),
        )
        _idx("topic_memberships", "ix_topic_memberships_topic_id", ["topic_id"])
        _idx(
            "topic_memberships", "ix_topic_membership_finding",
            ["finding_id", "finding_revision"],
        )

    if "intelligence_jobs" not in existing:
        op.create_table(
            "intelligence_jobs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("request_key", sa.String(36), nullable=False),
            sa.Column("fingerprint", sa.String(64), nullable=False),
            sa.Column(
                "authorization_fingerprint", sa.String(64), nullable=False, server_default=""
            ),
            sa.Column("level", sa.String(8), nullable=False, server_default="L1"),
            sa.Column("mode", sa.String(24), nullable=False, server_default="extraction"),
            sa.Column("purpose", sa.String(64), nullable=False, server_default="self"),
            sa.Column("target_fingerprint", sa.String(64), nullable=False),
            sa.Column("target_snapshot", sa.JSON, nullable=False, server_default="{}"),
            sa.Column("policy", sa.String(32), nullable=False, server_default=""),
            sa.Column("prompt_version", sa.String(32), nullable=False, server_default=""),
            sa.Column("schema_version", sa.String(32), nullable=False, server_default=""),
            sa.Column("pipeline_version", sa.String(32), nullable=False, server_default=""),
            sa.Column("selection", sa.JSON, nullable=False, server_default="{}"),
            sa.Column("manifest_hash", sa.String(64), nullable=False),
            sa.Column("token_id", sa.String(36), nullable=True),
            sa.Column("grant_id", sa.String(36), nullable=True),
            sa.Column("authorization_expiry", sa.DateTime(timezone=True), nullable=True),
            sa.Column("deletion_epoch", sa.Integer, nullable=False, server_default="0"),
            sa.Column("execution_state", sa.String(20), nullable=False, server_default="queued"),
            sa.Column("review_state", sa.String(20), nullable=False, server_default="none"),
            sa.Column("billing_state", sa.String(20), nullable=False, server_default="available"),
            sa.Column("revision", sa.Integer, nullable=False, server_default="1"),
            sa.Column("budget", sa.Integer, nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "request_key", name="uq_intelligence_job"),
        )
        _idx("intelligence_jobs", "ix_intelligence_jobs_user_id", ["user_id"])
        _idx("intelligence_jobs", "ix_intelligence_jobs_execution_state", ["execution_state"])

    if "intelligence_units" not in existing:
        op.create_table(
            "intelligence_units",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("job_id", sa.String(36), nullable=False),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("position", sa.Integer, nullable=False),
            sa.Column("stage", sa.String(16), nullable=False, server_default="extract"),
            sa.Column("target_refs", sa.JSON, nullable=False, server_default="[]"),
            sa.Column("context_refs", sa.JSON, nullable=False, server_default="[]"),
            sa.Column("context_hash", sa.String(64), nullable=False),
            sa.Column("coverage_key", sa.String(64), nullable=False),
            sa.Column("group_key", sa.String(160), nullable=True),
            sa.Column("reserve_estimate", sa.Integer, nullable=False, server_default="0"),
            sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
            sa.Column("attempt_no", sa.Integer, nullable=False, server_default="0"),
            sa.Column("lease_id", sa.String(36), nullable=True),
            sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("fence", sa.String(64), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("job_id", "position", name="uq_intelligence_unit_position"),
        )
        for column in ("job_id", "user_id", "coverage_key", "status"):
            op.create_index(f"ix_intelligence_units_{column}", "intelligence_units", [column])
        _idx(
            "intelligence_units", "ix_intelligence_unit_queue",
            ["status", "user_id", "created_at"],
        )

    if "intelligence_attempts" not in existing:
        op.create_table(
            "intelligence_attempts",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("job_id", sa.String(36), nullable=False),
            sa.Column("unit_id", sa.String(36), nullable=False),
            sa.Column("attempt_no", sa.Integer, nullable=False),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("lease_id", sa.String(36), nullable=True),
            sa.Column("fence", sa.String(64), nullable=False, server_default=""),
            sa.Column("payload_hash", sa.String(64), nullable=False),
            sa.Column("target_fingerprint", sa.String(64), nullable=False),
            sa.Column("reserved_tokens", sa.Integer, nullable=False, server_default="0"),
            sa.Column("actual_in", sa.Integer, nullable=True),
            sa.Column("actual_out", sa.Integer, nullable=True),
            sa.Column("billing_state", sa.String(20), nullable=False, server_default="held"),
            sa.Column("dispatch_state", sa.String(20), nullable=False, server_default="queued"),
            sa.Column("error_code", sa.String(80), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("unit_id", "attempt_no", name="uq_intelligence_attempt"),
        )
        for column in ("job_id", "unit_id", "user_id"):
            op.create_index(f"ix_intelligence_attempts_{column}", "intelligence_attempts", [column])
        _idx(
            "intelligence_attempts", "ix_intelligence_attempt_job",
            ["job_id", "billing_state"],
        )

    if "intelligence_coverage" not in existing:
        op.create_table(
            "intelligence_coverage",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(128), nullable=False),
            sa.Column("coverage_key", sa.String(64), nullable=False),
            sa.Column("state", sa.String(20), nullable=False, server_default="success"),
            sa.Column("latest_attempt_id", sa.String(36), nullable=True),
            sa.Column("unit_fingerprint", sa.String(64), nullable=True),
            sa.Column("candidate_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "coverage_key", name="uq_intelligence_coverage"),
        )
        _idx("intelligence_coverage", "ix_intelligence_coverage_user_id", ["user_id"])


def downgrade() -> None:
    for table in reversed(TABLES):
        if table in _tables():
            op.drop_table(table)
