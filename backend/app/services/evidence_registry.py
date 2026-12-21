"""Read-only bridge from existing domain sources to typed evidence.

No parallel evidence body store is created. Every resolver checks owner,
current revision, source association and exact citation spans. The returned
``excerpt`` is only for explicitly authorised review/local actions; callers
that need business use must go through ``personal_evidence_policy``.
"""

from sqlalchemy import select

from app.models.chat_archive import (
    ChatArchiveMessage,
    ChatArchiveSession,
    ChatInsight,
    ChatInsightCitation,
)
from app.models.personal_interview import PersonalInterview
from app.models.personal_profile import (
    PersonalClaim,
    PersonalClaimVersion,
    PersonalImportBatch,
    PersonalImportMessage,
    PersonalImportMessageSource,
)
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services import personal_profile as profile

PREFIXES = (
    "record:",
    "claim:",
    "import-item:",
    "import:",
    "interview:",
    "chat-insight:",
    "chat_message:",
    "chat_insight:",
    "interview_answer:",
    "review_feedback:",
    "finding:",
)
_BUSINESS = {"assistant", "planning", "review", "export", "model_self_evidence"}


def _short(text: str, limit: int = 400) -> str:
    return text[:limit]


async def resolve(db, owner: str, reference: str, use: object | None = None) -> dict:
    if not isinstance(reference, str) or ":" not in reference:
        raise LookupError("证据引用格式无效")
    kind, identifier = reference.split(":", 1)
    if not identifier or kind not in {prefix[:-1] for prefix in PREFIXES}:
        raise LookupError("不支持的证据引用")
    action = getattr(use, "action", "local_view")
    if kind in ("chat-insight", "chat_insight"):
        result = await _insight(db, owner, identifier)
    elif kind == "finding":
        result = await _finding(db, owner, identifier)
    elif kind == "record":
        result = await _record(db, owner, identifier)
    elif kind == "claim":
        result = await _claim(db, owner, identifier)
    elif kind in ("import-item", "import"):
        result = await _import_item(db, owner, identifier)
    elif kind in ("interview", "interview_answer"):
        result = await _interview(db, owner, identifier)
    elif kind == "chat_message":
        result = await _chat_message(db, owner, identifier)
    elif kind == "review_feedback":
        result = await _review_feedback(db, owner, identifier)
    else:
        raise LookupError("该来源类型尚未提供只读解析器")
    allowed = result.get("evidence_allowed", False)
    if action in _BUSINESS:
        if not allowed:
            result["excerpt"] = ""
        # A3: current-use actions never consume a retained historical version.
        if result.get("is_current") is False:
            result["excerpt"] = ""
            result["evidence_allowed"] = False
            result["status"] = "historical"
    return result


async def _chat_message(db, owner: str, identifier: str) -> dict:
    message = await db.get(ChatArchiveMessage, identifier, populate_existing=True)
    if message is None or message.forgotten:
        raise LookupError("消息不存在或已撤回")
    session = await db.get(ChatArchiveSession, message.session_id)
    if session is None or session.user_id != owner:
        raise LookupError("消息不存在或已撤回")
    allowed = bool(session.self_sender and message.sender == session.self_sender)
    return {
        "kind": "chat_message",
        "source_id": message.id,
        "source_version": message.content_hash,
        "owner": owner,
        "subject": "self" if allowed else "other",
        "evidence_allowed": allowed,
        "subject_allowed": allowed,
        "observed_at": message.occurred_at,
        "known_at": session.created_at if hasattr(session, "created_at") else None,
        "purpose": "self",
        "privacy_scope": "personal",
        "status": "active",
        "level": "self_report",
        "excerpt": _short(message.text),
        "allowed_purposes": [],
    }


async def _insight(db, owner: str, identifier: str) -> dict:
    source_id, _, version = identifier.partition(":")
    row = await db.get(ChatInsight, source_id, populate_existing=True)
    if row is None or row.user_id != owner:
        raise LookupError("认知不存在或已撤回")
    if row.status in ("withdrawn", "rejected"):
        return _blocked("chat_insight", owner, source_id, row.status, row.revision)
    records = await db.execute(
        select(ChatInsightCitation, ChatArchiveMessage, ChatArchiveSession)
        .join(ChatArchiveMessage, ChatArchiveMessage.id == ChatInsightCitation.message_id)
        .join(ChatArchiveSession, ChatArchiveSession.id == ChatArchiveMessage.session_id)
        .where(
            ChatInsightCitation.insight_id == row.id,
            ChatArchiveSession.user_id == owner,
            ChatArchiveMessage.forgotten.is_(False),
        )
        .order_by(ChatArchiveMessage.occurred_at.desc().nulls_last(), ChatArchiveMessage.id)
    )
    excerpts = []
    for citation, message, _session in records:
        start, end = citation.start, citation.end
        if not (0 <= start < end <= len(message.text)):
            continue
        excerpts.append(
            {
                "message_id": message.id,
                "start": start,
                "end": end,
                "role": citation.role or "support",
                "subject": citation.subject or "self",
                "observed_at": message.occurred_at,
                "quote": message.text[start:end],
                "span_hash": citation.span_hash,
                "source_version": citation.source_version,
            }
        )
    if not excerpts:
        raise LookupError("认知已失去可核对的原文依据")
    claim = await db.get(PersonalClaim, row.claim_id) if row.claim_id else None
    allowed = row.status == "confirmed" and bool(claim) and profile.allows_purpose(claim, "self")
    return {
        "kind": "chat_insight",
        "source_id": row.id,
        "source_version": version or str(row.revision),
        "owner": owner,
        "subject": "self",
        "evidence_allowed": allowed,
        "subject_allowed": True,
        "observed_at": excerpts[0]["observed_at"],
        "known_at": row.created_at,
        "purpose": "self",
        "privacy_scope": "personal",
        "status": row.status,
        "level": row.level or row.semantic_level or "self_report",
        "excerpt": excerpts[0]["quote"],
        "excerpts": excerpts,
        "claim_id": row.claim_id,
        "claim_allowed": allowed,
        "allowed_purposes": list(claim.allowed_purposes or []) if claim else [],
        "evidence_revision": row.evidence_revision,
    }


async def _finding(db, owner: str, identifier: str) -> dict:
    """Resolve a confirmed Finding through its exact citations to live sources.

    A finding is never itself a fact authority: it only carries the claim/version
    it was confirmed into and the exact source refs used for that confirmation.
    Business use therefore depends on the claim's purposes and the source gate.
    """
    from app.models.personal_finding import FindingCitation, PersonalFinding
    from app.models.personal_profile import PersonalClaim

    finding_id, _, version = identifier.partition(":")
    row = await db.get(PersonalFinding, finding_id, populate_existing=True)
    if row is None or row.user_id != owner or row.status in ("rejected", "withdrawn", "deleted"):
        raise LookupError("认知不存在或已撤回")
    # R09: a current-use ref must name the exact revision it was confirmed at.
    # A bare legacy id is only a retained historical read, never live authority.
    if version and (not version.isdecimal() or int(version) != row.current_revision):
        historical = True
        wanted = int(version) if version.isdecimal() else row.current_revision
    else:
        historical = False
        wanted = row.current_revision
    claim = await db.get(PersonalClaim, row.claim_id) if row.claim_id else None
    allowed = (
        row.status == "confirmed" and not historical
        and bool(claim) and profile.allows_purpose(claim, "self")
    )
    citations = await db.execute(
        select(FindingCitation)
        .where(
            FindingCitation.finding_id == row.id,
            FindingCitation.finding_revision == wanted,
            FindingCitation.state == "active",
            FindingCitation.role == "support",
        )
        .limit(50)
    )
    excerpts = []
    source_ref_list: list[str] = []
    from app.services.intelligence import source_refs

    # R09: every frozen support citation must still resolve. One surviving
    # excerpt is not proof that the complete necessary set is still available.
    for item in citations.scalars().all():
        source_ref_list.append(
            f"{item.source_kind}:{item.source_id}:{item.source_version}"
        )
        try:
            # A3: bind the exact identity_revision recorded with the citation.
            # A historical version must never be authorised by the entity's
            # *current* state; source_refs checks owner, deletion, version and
            # identity under one gate and refuses to return text on mismatch.
            resolved = await source_refs.resolve(db, owner, {
                "kind": item.source_kind, "source_id": item.source_id,
                "source_version": item.source_version,
                "span_start": item.span_start, "span_end": item.span_end,
                "span_hash": item.span_hash, "subject": item.subject,
                "identity_revision": item.identity_revision,
            })
        except (source_refs.RefError, LookupError, ValueError, KeyError, TypeError) as exc:
            raise LookupError("认知的必要来源无法解析，请重新核对") from exc
        excerpts.append({
            "source_kind": item.source_kind, "source_id": item.source_id,
            "span_start": item.span_start, "span_end": item.span_end,
            "role": item.role, "quote": resolved["quote"],
        })
    if not excerpts:
        raise LookupError("认知已失去可核对的原文依据")
    return {
        "kind": "finding",
        "source_id": row.id,
        "source_version": str(wanted),
        "is_current": not historical,
        "source_refs": source_ref_list,
        "provenance": "model_derived" if claim else "legacy_unknown",
        "owner": owner,
        "subject": "self",
        "evidence_allowed": allowed,
        "subject_allowed": True,
        "observed_at": None,
        "known_at": row.updated_at,
        "purpose": "self",
        "privacy_scope": claim.privacy_scope if claim else "private",
        "status": row.status,
        "level": "self_report",
        "excerpt": _short(excerpts[0]["quote"]),
        "excerpts": excerpts,
        "claim_id": row.claim_id,
        "claim_allowed": allowed,
        "allowed_purposes": list(claim.allowed_purposes or []) if claim else [],
    }


def _blocked(kind: str, owner: str, source_id: str, status: str, revision: int) -> dict:
    return {
        "kind": kind,
        "source_id": source_id,
        "source_version": str(revision),
        "owner": owner,
        "subject": "unknown",
        "evidence_allowed": False,
        "subject_allowed": False,
        "observed_at": None,
        "known_at": None,
        "purpose": None,
        "privacy_scope": "private",
        "status": status,
        "level": "self_report",
        "excerpt": "",
        "allowed_purposes": [],
    }


async def _record(db, owner: str, identifier: str) -> dict:
    source_id, _, version = identifier.partition(":")
    row = await db.get(PersonalRecord, source_id, populate_existing=True)
    if row is None or row.user_id != owner or row.deleted_at is not None:
        raise LookupError("记录不存在或已删除")
    try:
        wanted = int(version) if version else row.revision
    except ValueError as exc:
        raise LookupError("记录版本无效") from exc
    item = await db.get(PersonalRecordVersion, (row.id, wanted))
    if item is None:
        raise LookupError("记录版本不可用")
    subject = getattr(item, "material_subject", "self") or "self"
    allowed_subject = subject == "self"
    return {
        "kind": "record",
        "source_id": row.id,
        "source_version": str(item.revision),
        "owner": owner,
        # M11: the material's own subject, not a blanket "self" assumption.
        "subject": subject,
        "evidence_allowed": allowed_subject,
        "subject_allowed": allowed_subject,
        "observed_at": item.event_date,
        "known_at": row.recorded_at,
        "purpose": "self",
        "privacy_scope": "personal",
        "status": "active",
        "level": "self_report",
        "excerpt": _short(item.body),
        "source_note": getattr(item, "source_note", None),
        "allowed_purposes": [],
        "is_current": wanted == row.revision,
    }


async def _claim(db, owner: str, identifier: str) -> dict:
    source_id, _, version = identifier.partition(":")
    row = await db.get(PersonalClaim, source_id, populate_existing=True)
    if row is None or row.user_id != owner or row.deleted_at is not None:
        raise LookupError("陈述不存在或已撤回")
    query = select(PersonalClaimVersion).where(
        PersonalClaimVersion.claim_id == row.id,
        PersonalClaimVersion.user_id == owner,
        PersonalClaimVersion.approval_status == "confirmed",
    )
    if version and version.isdecimal():
        query = query.where(PersonalClaimVersion.revision == int(version))
    else:
        query = query.where(PersonalClaimVersion.known_to.is_(None))
    item = await db.scalar(query.order_by(PersonalClaimVersion.revision.desc()).limit(1))
    if item is None:
        raise LookupError("陈述当前版本不可用")
    return {
        "kind": "claim",
        "source_id": row.id,
        "source_version": str(item.revision),
        "owner": owner,
        "subject": "self",
        "evidence_allowed": True,
        "subject_allowed": True,
        "observed_at": item.valid_from,
        "known_at": item.known_from,
        "purpose": "self",
        "privacy_scope": row.privacy_scope,
        "status": "active",
        "level": "self_report",
        "excerpt": _short(item.context_excerpt or profile._excerpt(item.value)),
        "allowed_purposes": list(row.allowed_purposes or []),
        "is_current": item.known_to is None,
        # Provenance derivation input for the single eligibility gate; the
        # claim's own refs decide whether it is an independent user statement.
        "source_refs": list(item.source_refs or []),
        # F3: persisted server-assigned authority; a migrated legacy_unknown
        # fragment stays quarantined even through evidence-resolution paths.
        "provenance": item.provenance,
    }


async def _import_item(db, owner: str, identifier: str) -> dict:
    batch_id, _, identity = identifier.partition(":")
    if not batch_id or not identity:
        raise LookupError("导入证据引用不完整")
    batch = await db.get(PersonalImportBatch, batch_id, populate_existing=True)
    if batch is None or batch.user_id != owner or batch.deleted_at is not None:
        raise LookupError("导入批次不存在或已撤回")
    query = select(PersonalImportMessage).where(
        PersonalImportMessage.user_id == owner,
        PersonalImportMessage.batch_id == batch_id,
        PersonalImportMessage.primary_branch.is_(True),
        PersonalImportMessage.role.in_(("user", "human", "我")),
    )
    row = await db.scalar(query.where(PersonalImportMessage.identity == identity).limit(1))
    extra = await db.scalar(
        select(PersonalImportMessageSource)
        .where(
            PersonalImportMessageSource.owner_id == owner,
            PersonalImportMessageSource.batch_id == batch_id,
            PersonalImportMessageSource.identity == identity,
        )
        .limit(1)
    )
    if row is None and extra is not None:
        row = await db.get(PersonalImportMessage, extra.message_id)
    if row is None:
        raise LookupError("导入消息不可用")
    return {
        "kind": "import_item",
        "source_id": row.id,
        "source_version": row.content_version,
        "owner": owner,
        "subject": "self",
        "evidence_allowed": True,
        "subject_allowed": True,
        "observed_at": row.occurred_at,
        "known_at": batch.created_at,
        "purpose": "self",
        "privacy_scope": "personal",
        "status": "active",
        "level": "self_report",
        "excerpt": _short(row.content),
        "allowed_purposes": [],
    }


async def _interview(db, owner: str, identifier: str) -> dict:
    parts = identifier.split(":")
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise LookupError("访谈证据引用不完整")
    interview_id, question_id = parts[0], parts[1]
    wanted = parts[2] if len(parts) > 2 else None
    row = await db.get(PersonalInterview, interview_id, populate_existing=True)
    if row is None or row.user_id != owner or row.deleted_at is not None:
        raise LookupError("访谈不存在或已删除")
    answer = (row.answers or {}).get(question_id)
    if not answer or answer.get("skipped") or not answer.get("answer"):
        raise LookupError("该问题尚无有效回答")
    revision = str(answer.get("revision", 1))
    if wanted is not None and wanted != revision:
        raise LookupError("访谈回答版本已变化，请重新选择")
    return {
        "kind": "interview_answer",
        "source_id": interview_id,
        "source_version": revision,
        "is_current": True,
        "owner": owner,
        "subject": "self",
        "evidence_allowed": True,
        "subject_allowed": True,
        "observed_at": None,
        "known_at": getattr(row, "created_at", None),
        "purpose": "self",
        "privacy_scope": "personal",
        "status": "active",
        "level": "self_report",
        "excerpt": _short(str(answer["answer"])),
        "allowed_purposes": [],
    }


async def _review_feedback(db, owner: str, identifier: str) -> dict:
    """A review feedback revision is an exact, user-authored source (A3/D4)."""

    from sqlalchemy import select

    from app.models.personal_reflection import PersonalReviewFeedback
    from app.services.intelligence import source_refs

    feedback_id, _, version = identifier.partition(":")
    if not feedback_id:
        raise LookupError("复盘反馈引用不完整")
    query = select(PersonalReviewFeedback).where(
        PersonalReviewFeedback.user_id == owner,
        PersonalReviewFeedback.feedback_id == feedback_id,
        PersonalReviewFeedback.deleted_at.is_(None),
    )
    if version.isdecimal():
        query = query.where(PersonalReviewFeedback.revision == int(version))
    row = await db.scalar(query.order_by(PersonalReviewFeedback.revision.desc()))
    if row is None:
        raise LookupError("复盘反馈不存在或已撤回")
    text = row.reason
    try:
        resolved = await source_refs.resolve(db, owner, {
            "kind": "review_feedback", "source_id": feedback_id,
            "source_version": str(row.revision),
            "span_start": 0, "span_end": len(text),
            "span_hash": source_refs.span_hash(text, 0, len(text)),
            "subject": "self",
        })
    except (source_refs.RefError, ValueError, KeyError, TypeError) as exc:
        raise LookupError("复盘反馈引用无效") from exc
    return {
        "kind": "review_feedback",
        "source_id": feedback_id,
        "source_version": resolved["source_version"],
        "owner": owner,
        "subject": "self",
        "evidence_allowed": True,
        "subject_allowed": True,
        "observed_at": row.created_at,
        "known_at": row.created_at,
        "purpose": "self",
        "privacy_scope": "personal",
        "status": "active",
        "level": "self_report",
        "excerpt": _short(text),
        "allowed_purposes": [],
        "is_current": resolved.get("is_current", True),
    }
