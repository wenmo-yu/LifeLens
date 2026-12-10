"""Account-owned conversation archives and evidence-backed analysis."""

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ChatArchiveBatch(Base):
    __tablename__ = "chat_archive_batches"
    __table_args__ = (UniqueConstraint("user_id", "request_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    request_key: Mapped[str] = mapped_column(String(36))
    fingerprint: Mapped[str] = mapped_column(String(64))
    account: Mapped[str] = mapped_column(String(120))
    time_zone: Mapped[str] = mapped_column(String(128))
    filenames: Mapped[list] = mapped_column(JSON)
    summary: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    publication_state: Mapped[str] = mapped_column(String(20), default="published")


class ChatSourceAccount(Base):
    """Stable local UUID for an external chat account; display names never identify it."""

    __tablename__ = "chat_source_accounts"
    __table_args__ = (UniqueConstraint("user_id", "platform", "account_uuid"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    platform: Mapped[str] = mapped_column(String(32))
    account_uuid: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(200))
    external_self_id: Mapped[str | None] = mapped_column(String(200))
    identity_revision: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ChatParticipantBinding(Base):
    """User-confirmed meaning of a raw sender identifier within an explicit scope."""

    __tablename__ = "chat_participant_bindings"
    __table_args__ = (UniqueConstraint("user_id", "scope_key", "raw_sender", "binding_revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    account_uuid: Mapped[str | None] = mapped_column(String(64))
    scope_key: Mapped[str] = mapped_column(String(160))
    raw_sender: Mapped[str] = mapped_column(String(200))
    display_label: Mapped[str | None] = mapped_column(String(200))
    confirmed_as: Mapped[str] = mapped_column(String(16), default="unknown")
    binding_revision: Mapped[int] = mapped_column(default=1)
    confirmed_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ChatArchiveSession(Base):
    __tablename__ = "chat_archive_sessions"
    __table_args__ = (UniqueConstraint("user_id", "account", "source_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    account: Mapped[str] = mapped_column(String(120))
    source_key: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16))
    platform: Mapped[str] = mapped_column(String(32))
    participants: Mapped[dict] = mapped_column(JSON)
    self_sender: Mapped[str | None] = mapped_column(String(200))
    identity_revision: Mapped[int] = mapped_column(default=0)
    account_id: Mapped[str | None] = mapped_column(String(36))
    account_uuid: Mapped[str | None] = mapped_column(String(64))
    source_generation: Mapped[int] = mapped_column(default=1)
    revision: Mapped[int]


class ChatArchiveMessage(Base):
    __tablename__ = "chat_archive_messages"
    __table_args__ = (
        UniqueConstraint("session_id", "source_key"),
        Index("ix_chat_archive_message_window", "session_id", "occurred_at", "id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_archive_sessions.id"))
    source_key: Mapped[str] = mapped_column(String(64))
    sender: Mapped[str | None] = mapped_column(String(200))
    sender_name: Mapped[str | None] = mapped_column(String(200))
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    text: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))
    stable_id: Mapped[bool]
    content_hash: Mapped[str] = mapped_column(String(64))
    external_id: Mapped[str | None] = mapped_column(String(200))
    reply_to: Mapped[str | None] = mapped_column(String(200))
    format: Mapped[str | None] = mapped_column(String(32))
    format_version: Mapped[str | None] = mapped_column(String(32))
    forgotten: Mapped[bool] = mapped_column(default=False, index=True)
    source_version: Mapped[str | None] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(16), default="self")
    account_id: Mapped[str | None] = mapped_column(String(36))


class ChatImportJob(Base):
    """Durable, owner-scoped import staging job independent of the in-memory scan pool."""

    __tablename__ = "chat_import_jobs"
    __table_args__ = (UniqueConstraint("user_id", "request_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    request_key: Mapped[str] = mapped_column(String(36))
    account: Mapped[str] = mapped_column(String(120))
    time_zone: Mapped[str] = mapped_column(String(128))
    source_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24), index=True)
    filenames: Mapped[list] = mapped_column(JSON)
    byte_count: Mapped[int]
    message_count: Mapped[int]
    cursor: Mapped[int]
    error: Mapped[str | None] = mapped_column(String(250))
    revision: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    manifest: Mapped[dict] = mapped_column(JSON, default=dict)
    parser_version: Mapped[str] = mapped_column(String(32), default="v1")
    source_title: Mapped[str] = mapped_column(String(200), default="")
    conflict_report: Mapped[list] = mapped_column(JSON, default=list)
    published_batch_id: Mapped[str | None] = mapped_column(String(36))


class ChatImportStagedMessage(Base):
    __tablename__ = "chat_import_staged_messages"
    __table_args__ = (
        UniqueConstraint("job_id", "scope_key"),
        Index("ix_chat_import_staged_session", "job_id", "session_key", "ordinal"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("chat_import_jobs.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    ordinal: Mapped[int]
    session_key: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16))
    platform: Mapped[str] = mapped_column(String(32))
    sender: Mapped[str | None] = mapped_column(String(200))
    sender_name: Mapped[str | None] = mapped_column(String(200))
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    message_type: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    stable_id: Mapped[bool]
    source_key: Mapped[str] = mapped_column(String(64))
    content_hash: Mapped[str] = mapped_column(String(64))
    external_id: Mapped[str | None] = mapped_column(String(200))
    reply_to: Mapped[str | None] = mapped_column(String(200))
    format: Mapped[str] = mapped_column(String(32))
    format_version: Mapped[str] = mapped_column(String(32))
    locator: Mapped[str] = mapped_column(String(255))
    imported: Mapped[bool] = mapped_column(default=False, index=True)
    scope_key: Mapped[str] = mapped_column(String(160), default="")
    conflict: Mapped[str | None] = mapped_column(String(40))
    hash_conflict: Mapped[bool] = mapped_column(Boolean, default=False)


class ChatArchiveLink(Base):
    __tablename__ = "chat_archive_links"

    batch_id: Mapped[str] = mapped_column(ForeignKey("chat_archive_batches.id"), primary_key=True)
    message_id: Mapped[str] = mapped_column(
        ForeignKey("chat_archive_messages.id"),
        primary_key=True,
        index=True,
    )
    locator: Mapped[str] = mapped_column(String(255))


class ChatAnalysisJob(Base):
    """One authorisation spanning several archive sessions with a shared token budget."""

    __tablename__ = "chat_analysis_jobs"
    __table_args__ = (UniqueConstraint("user_id", "request_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    request_key: Mapped[str] = mapped_column(String(36))
    selection: Mapped[dict] = mapped_column(JSON)
    fingerprint: Mapped[str] = mapped_column(String(64))
    target: Mapped[dict] = mapped_column(JSON)
    policy_version: Mapped[str] = mapped_column(String(32))
    purpose: Mapped[str] = mapped_column(String(64))
    token_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(24), index=True)
    revision: Mapped[int]
    total_budget: Mapped[int]
    reserved: Mapped[int]
    charged: Mapped[int]
    usage_unknown: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    execution_status: Mapped[str] = mapped_column(String(20), default="queued")
    review_status: Mapped[str] = mapped_column(String(20), default="none")
    budget_status: Mapped[str] = mapped_column(String(20), default="available")
    allowed_actions: Mapped[list] = mapped_column(JSON, default=list)
    ledger: Mapped[dict] = mapped_column(JSON, default=dict)
    manifest: Mapped[list] = mapped_column(JSON, default=list)
    last_dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_generation: Mapped[int] = mapped_column(default=1)


class ChatAnalysisJobSession(Base):
    __tablename__ = "chat_analysis_job_sessions"
    __table_args__ = (UniqueConstraint("job_id", "session_id"),)

    job_id: Mapped[str] = mapped_column(ForeignKey("chat_analysis_jobs.id"), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("chat_archive_sessions.id"), primary_key=True, index=True
    )
    child_run_id: Mapped[str] = mapped_column(String(36))
    revision: Mapped[int]
    identity_revision: Mapped[int]
    counts: Mapped[dict] = mapped_column(JSON)
    allocation: Mapped[int]
    execution_status: Mapped[str] = mapped_column(String(20), default="queued")
    review_status: Mapped[str] = mapped_column(String(20), default="none")
    processed_messages: Mapped[int] = mapped_column(default=0)
    excluded_reason: Mapped[str | None] = mapped_column(String(120))


class ChatAnalysisCoverage(Base):
    """Immutable per-message analysis receipt; no_candidate is processed, not success."""

    __tablename__ = "chat_analysis_coverage"
    __table_args__ = (UniqueConstraint("coverage_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    coverage_key: Mapped[str] = mapped_column(String(64), unique=True)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    message_id: Mapped[str] = mapped_column(String(36), index=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    identity_revision: Mapped[int]
    analysis_type: Mapped[str] = mapped_column(String(24))
    policy_version: Mapped[str] = mapped_column(String(32))
    model_identity: Mapped[str] = mapped_column(String(120))
    context_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), index=True)
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    shard_id: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempt_id: Mapped[str | None] = mapped_column(String(36), index=True)
    receipt_hash: Mapped[str | None] = mapped_column(String(64))
    receipt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    receipt: Mapped[dict | None] = mapped_column(JSON)
    source_generation: Mapped[int] = mapped_column(default=1)
    legacy: Mapped[bool] = mapped_column(Boolean, default=False)


class ChatAnalysisAttempt(Base):
    """Immutable record of one real model call attempt and its usage receipt."""

    __tablename__ = "chat_analysis_attempts"
    __table_args__ = (UniqueConstraint("run_id", "shard_id", "attempt_no"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    job_id: Mapped[str | None] = mapped_column(String(36))
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    shard_id: Mapped[int]
    attempt_no: Mapped[int]
    fence: Mapped[str] = mapped_column(String(64))
    lease: Mapped[str | None] = mapped_column(String(36))
    payload_hash: Mapped[str] = mapped_column(String(64))
    target_fingerprint: Mapped[str] = mapped_column(String(64))
    reserved: Mapped[int]
    actual_usage: Mapped[int | None]
    usage_status: Mapped[str] = mapped_column(String(20), default="unknown")
    dispatch_state: Mapped[str] = mapped_column(String(20), default="queued")
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChatAnalysisRunInsight(Base):
    """Many-to-many effects produced by one analysis run."""

    __tablename__ = "chat_analysis_run_insights"

    run_id: Mapped[str] = mapped_column(
        ForeignKey("chat_analysis_runs.id"), primary_key=True, index=True
    )
    insight_id: Mapped[str] = mapped_column(
        ForeignKey("chat_insights.id"), primary_key=True, index=True
    )
    effect: Mapped[str] = mapped_column(String(24))
    insight_revision: Mapped[int]
    review_needed: Mapped[bool] = mapped_column(default=False)


class ChatAnalysisRun(Base):
    __tablename__ = "chat_analysis_runs"
    __table_args__ = (UniqueConstraint("user_id", "request_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    token_id: Mapped[str | None] = mapped_column(String(36))
    job_id: Mapped[str | None] = mapped_column(ForeignKey("chat_analysis_jobs.id"), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_archive_sessions.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(36))
    fingerprint: Mapped[str] = mapped_column(String(64))
    target: Mapped[dict] = mapped_column(JSON)
    selection: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(24), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    budget: Mapped[int]
    charged: Mapped[int]
    prompt_tokens: Mapped[int]
    completion_tokens: Mapped[int]
    unknown_usage: Mapped[int]
    shard_count: Mapped[int]
    error: Mapped[str | None] = mapped_column(String(250))


class ChatAnalysisShard(Base):
    __tablename__ = "chat_analysis_shards"
    __table_args__ = (Index("ix_chat_analysis_queue", "run_id", "status", "position"),)

    run_id: Mapped[str] = mapped_column(ForeignKey("chat_analysis_runs.id"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    message_ids: Mapped[list] = mapped_column(JSON)
    stage: Mapped[str] = mapped_column(String(16), default="extract")
    payload_hash: Mapped[str | None] = mapped_column(String(64))
    reserve: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))
    attempts: Mapped[int]
    lease: Mapped[str | None] = mapped_column(String(36))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(250))


class ChatInsight(Base):
    __tablename__ = "chat_insights"
    __table_args__ = (
        UniqueConstraint("user_id", "identity"),
        Index("ix_chat_insight_review", "user_id", "status", "created_at", "id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128))
    run_id: Mapped[str] = mapped_column(ForeignKey("chat_analysis_runs.id"), index=True)
    identity: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(24))
    topic_key: Mapped[str | None] = mapped_column(String(64), index=True)
    stance: Mapped[str | None] = mapped_column(String(12))
    statement: Mapped[str] = mapped_column(Text)
    limitation: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20))
    level: Mapped[str] = mapped_column(String(20), default="self_report")
    temporal_scope: Mapped[str | None] = mapped_column(String(120))
    scene_scope: Mapped[str | None] = mapped_column(String(120))
    observed_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observed_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_supported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evidence_revision: Mapped[int] = mapped_column(default=1)
    counter_evidence_count: Mapped[int] = mapped_column(default=0)
    revision: Mapped[int]
    claim_id: Mapped[str | None] = mapped_column(String(36))
    targets: Mapped[list | None] = mapped_column(JSON)
    history: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    statement_hash: Mapped[str | None] = mapped_column(String(64))
    applicability: Mapped[str] = mapped_column(String(20), default="unknown")
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    claim_version: Mapped[int | None]
    source_manifest_hash: Mapped[str | None] = mapped_column(String(64))
    modality: Mapped[str] = mapped_column(String(32), default="self_report")
    topic_id: Mapped[str | None] = mapped_column(String(36), index=True)
    semantic_level: Mapped[str] = mapped_column(String(20), default="self_report")
    confidence_band: Mapped[str] = mapped_column(String(20), default="unverified")
    migration_state: Mapped[str | None] = mapped_column(String(64), default="")


class ChatInsightTopic(Base):
    """Owner-scoped, human-readable topic; semantic keys are召回 hints only."""

    __tablename__ = "chat_insight_topics"
    __table_args__ = (UniqueConstraint("user_id", "topic_id", "revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    topic_id: Mapped[str] = mapped_column(String(36))
    label: Mapped[str] = mapped_column(String(200))
    semantic_key: Mapped[str | None] = mapped_column(String(120))
    revision: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ChatInsightTopicMembership(Base):
    __tablename__ = "chat_insight_topic_memberships"
    __table_args__ = (UniqueConstraint("topic_id", "insight_id", "relation", "revision"),)

    topic_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    insight_id: Mapped[str] = mapped_column(String(36), primary_key=True, index=True)
    relation: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[str] = mapped_column(String(20), default="unverified")
    review_state: Mapped[str] = mapped_column(String(20), default="pending")
    revision: Mapped[int]


class ChatInsightCitation(Base):
    __tablename__ = "chat_insight_citations"

    insight_id: Mapped[str] = mapped_column(ForeignKey("chat_insights.id"), primary_key=True)
    message_id: Mapped[str] = mapped_column(
        ForeignKey("chat_archive_messages.id"),
        primary_key=True,
        index=True,
    )
    start: Mapped[int]
    end: Mapped[int]
    role: Mapped[str] = mapped_column(String(16), default="support")
    source_version: Mapped[str | None] = mapped_column(String(64))
    span_hash: Mapped[str | None] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(16), default="self")
