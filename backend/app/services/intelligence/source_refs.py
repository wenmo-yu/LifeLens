"""Canonical source references with exact, verifiable text spans.

Returns the authoritative full text to internal validators; callers must apply
the evidence policy before returning any excerpt to a user or model. Spans are
Unicode code point half-open offsets against the stored, normalised text.
"""

from __future__ import annotations

import hashlib

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_archive import ChatArchiveMessage, ChatArchiveSession
from app.models.personal_interview import PersonalInterview
from app.models.personal_profile import (
    PersonalImportBatch,
    PersonalImportMessage,
    PersonalImportMessageSource,
)
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.models.personal_reflection import PersonalReviewFeedback

SUPPORTED = {
    "chat_message",
    "import_item",
    "record",
    "interview_answer",
    "review_feedback",
}

SELF_ROLES = {"user", "human", "我"}


class RefError(ValueError):
    pass


def span_hash(text: str, start: int, end: int) -> str:
    return hashlib.sha256(text[start:end].encode("utf-8")).hexdigest()


async def resolve(
    db: AsyncSession, owner: str, ref: dict, *, require_current: bool = False,
) -> dict:
    """Resolve a canonical ref to its authoritative text and identity metadata.

    ``ref`` keys: kind, source_id, source_version, span_start, span_end,
    subject (requested), identity_revision. Raises ``RefError`` on any mismatch.

    A3: ``require_current`` is set by business/model actions. It refuses a
    historical version: the ref must name the entity's currently effective
    version. Local history review leaves it False and may read retained old
    versions, which are explicitly marked ``is_current=False``.
    """
    kind = ref.get("kind")
    if kind not in SUPPORTED:
        raise RefError("不支持的证据来源类型")
    source_id = str(ref.get("source_id") or "")
    version = str(ref.get("source_version") or "")
    start = ref.get("span_start")
    end = ref.get("span_end")
    if not isinstance(start, int) or not isinstance(end, int) or not (0 <= start < end):
        raise RefError("引用区间无效")

    if kind == "chat_message":
        result = await _chat_message(db, owner, source_id)
    elif kind == "import_item":
        result = await _import_item(db, owner, source_id)
    elif kind == "record":
        result = await _record(db, owner, source_id, version)
    elif kind == "review_feedback":
        result = await _review_feedback(db, owner, source_id, version)
    else:
        result = await _interview_answer(db, owner, source_id)

    text = result["text"]
    if end > len(text):
        raise RefError("引用区间超出原文长度")
    computed = span_hash(text, start, end)
    supplied = ref.get("span_hash")
    if supplied and supplied != computed:
        raise RefError("引文校验失败")
    # subject is server-determined; a client-provided subject is only a request.
    requested = ref.get("subject", "self")
    if requested != result["subject"]:
        raise RefError("引用身份与原文不符")
    if version and result["source_version"] and version != result["source_version"]:
        raise RefError("引用版本与当前原文不符")
    if (
        ref.get("identity_revision") is not None
        and result.get("identity_revision") is not None
        and ref["identity_revision"] != result["identity_revision"]
    ):
        raise RefError("身份代次与当前原文不符")
    # A3: current-use actions may not consume a retained historical version.
    if require_current and result.get("is_current") is False:
        raise RefError("历史版本只能用于本地回查，不能作为当前使用依据")
    result.update({"span_start": start, "span_end": end, "span_hash": computed})
    result["quote"] = text[start:end]
    return result


async def _chat_message(db: AsyncSession, owner: str, source_id: str) -> dict:
    message = await db.get(ChatArchiveMessage, source_id, populate_existing=True)
    if message is None or message.forgotten:
        raise RefError("聊天消息不存在或已撤回")
    session = await db.get(ChatArchiveSession, message.session_id)
    if session is None or session.user_id != owner:
        raise RefError("聊天消息不存在或已撤回")
    allowed = bool(session.self_sender and message.sender == session.self_sender)
    return {
        "kind": "chat_message",
        "source_id": message.id,
        "source_version": message.content_hash,
        "text": message.text,
        "subject": "self" if allowed else "other",
        "identity_revision": session.identity_revision,
        "observed_at": message.occurred_at,
        "origin_hint": f"{session.source_key}:{message.source_key}",
        # C3/K24: one logical conversation is one origin family regardless of
        # how many messages it contains (distinct message ids are NOT independent).
        "origin_group": f"chat:{session.source_key}",
        "is_current": True,
    }


async def _import_item(db: AsyncSession, owner: str, source_id: str) -> dict:
    """Resolve via effective source edges, not the physical anchor batch."""
    message = await db.get(PersonalImportMessage, source_id, populate_existing=True)
    if message is None or message.user_id != owner:
        raise RefError("导入消息不存在")
    edges = await db.scalars(
        select(PersonalImportMessageSource).where(
            PersonalImportMessageSource.owner_id == owner,
            PersonalImportMessageSource.message_id == message.id,
        )
    )
    batches = {
        edge.batch_id: edge
        for edge in edges.all()
        if await _active_batch(db, owner, edge.batch_id)
    }
    anchor = await db.get(PersonalImportBatch, message.batch_id)
    if anchor is not None and anchor.user_id == owner and anchor.deleted_at is None:
        batches.setdefault(anchor.id, None)
    if not batches:
        raise RefError("导入消息没有有效来源")
    subject = "self" if message.role in SELF_ROLES and message.primary_branch else "other"
    return {
        "kind": "import_item",
        "source_id": message.id,
        "source_version": message.content_version,
        "text": message.content,
        "subject": subject,
        "identity_revision": None,
        "observed_at": message.occurred_at,
        "origin_hint": f"import:{message.batch_id}:{message.identity}",
        # Same imported identity re-imported in another batch stays one family.
        "origin_group": f"import:{message.identity}",
        "is_current": True,
    }


async def _active_batch(db: AsyncSession, owner: str, batch_id: str) -> bool:
    batch = await db.get(PersonalImportBatch, batch_id)
    return batch is not None and batch.user_id == owner and batch.deleted_at is None


async def _record(db: AsyncSession, owner: str, source_id: str, version: str) -> dict:
    row = await db.get(PersonalRecord, source_id, populate_existing=True)
    if row is None or row.user_id != owner or row.deleted_at is not None:
        raise RefError("记录不存在或已删除")
    try:
        wanted = int(version) if version else row.revision
    except ValueError as exc:
        raise RefError("记录版本无效") from exc
    item = await db.get(PersonalRecordVersion, (row.id, wanted))
    if item is None:
        raise RefError("记录版本不可用")
    subject = getattr(item, "material_subject", "self") or "self"
    return {
        "kind": "record",
        "source_id": row.id,
        "source_version": str(item.revision),
        "text": item.body,
        "subject": subject,
        "identity_revision": None,
        "observed_at": None,
        "origin_hint": f"record:{row.id}:{item.revision}",
        "origin_group": f"record:{row.id}",
        "is_current": item.revision == row.revision,
    }


async def _interview_answer(db: AsyncSession, owner: str, source_id: str) -> dict:
    interview_id, sep, question_id = source_id.partition(":")
    if not sep or not question_id:
        raise RefError("访谈答案引用格式无效")
    row = await db.get(PersonalInterview, interview_id, populate_existing=True)
    if row is None or row.user_id != owner or row.deleted_at is not None:
        raise RefError("访谈不存在或已删除")
    answer = (row.answers or {}).get(question_id)
    if not answer or answer.get("skipped") or not answer.get("answer"):
        raise RefError("该问题尚无有效回答")
    return {
        "kind": "interview_answer",
        "source_id": source_id,
        "source_version": str(answer.get("revision", 1)),
        "text": str(answer["answer"]),
        "subject": "self",
        "identity_revision": None,
        "observed_at": None,
        "origin_hint": f"interview:{source_id}",
        # All answers of one interview share the same situation/origin family.
        "origin_group": f"interview:{interview_id}",
        "is_current": True,
    }


async def _review_feedback(
    db: AsyncSession, owner: str, source_id: str, version: str
) -> dict:
    query = select(PersonalReviewFeedback).where(
        PersonalReviewFeedback.user_id == owner,
        PersonalReviewFeedback.feedback_id == source_id,
        PersonalReviewFeedback.deleted_at.is_(None),
    )
    if version.isdecimal():
        query = query.where(PersonalReviewFeedback.revision == int(version))
    row = await db.scalar(query.order_by(PersonalReviewFeedback.revision.desc()))
    if row is None:
        raise RefError("复盘反馈不存在或已撤回")
    return {
        "kind": "review_feedback",
        "source_id": source_id,
        "source_version": str(row.revision),
        "text": row.reason,
        "subject": "self",
        "identity_revision": None,
        "observed_at": row.created_at,
        "origin_hint": f"review_feedback:{source_id}:{row.revision}",
        "origin_group": f"review_feedback:{source_id}",
        "is_current": row.revision == await _review_feedback_latest(db, owner, source_id),
    }


async def _review_feedback_latest(db: AsyncSession, owner: str, source_id: str) -> int:
    value = await db.scalar(select(func.max(PersonalReviewFeedback.revision)).where(
        PersonalReviewFeedback.user_id == owner,
        PersonalReviewFeedback.feedback_id == source_id,
        PersonalReviewFeedback.deleted_at.is_(None),
    ))
    return int(value or 0)


def canonical_ref_key(ref: dict, resolved: dict) -> str:
    """Stable identity of an atomic candidate from exact evidence, never from text."""
    parts = [
        resolved["kind"],
        resolved["source_id"],
        resolved["source_version"],
        str(resolved.get("identity_revision") or ""),
        str(ref["span_start"]),
        str(ref["span_end"]),
        resolved["span_hash"],
        ref.get("category", "self_report"),
        ref.get("modality", "assertion"),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
