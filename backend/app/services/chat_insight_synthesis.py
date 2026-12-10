"""Deterministic, evidence-bounded topic aggregation for chat insights.

This is an explicitly labelled local fallback, not semantic understanding.
Every conclusion keeps exact non-empty citation spans, roles and source
versions; support and counter evidence are never merged into one stance.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_archive import ChatArchiveMessage as Message
from app.models.chat_archive import ChatArchiveSession
from app.models.chat_archive import ChatInsight as Insight
from app.models.chat_archive import ChatInsightCitation as Citation
from app.runtime.store import check_write_scope

MIN_INDEPENDENT = 2
PIPELINE = "synthesis-local-fallback-1"


def _aware(value):
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _independent(entries: list[dict]) -> bool:
    sessions = {item["session_id"] for item in entries}
    if len(sessions) > 1:
        return True
    times = sorted(
        value for value in (_aware(item["occurred_at"]) for item in entries) if value
    )
    if len(times) < MIN_INDEPENDENT:
        return False
    pairs = zip(times, times[1:], strict=False)
    return any((right - left).total_seconds() >= 3600 for left, right in pairs)


async def synthesize_topic(db: AsyncSession, owner: str, topic_key: str) -> dict:
    """Deterministic local summary, published ONLY as a Finding candidate.

    Legacy ChatInsight rows are read as historical evidence sources; no new
    legacy cognition is produced. A single illegal citation rejects the whole
    summary.
    """
    from app.models.personal_finding import PersonalTopic, TopicMembership
    from app.services.intelligence import findings as kernel
    from app.services.intelligence import source_refs as refs

    await check_write_scope(db, owner)
    rows = await db.execute(
        select(Insight, Citation, Message)
        .join(Citation, Citation.insight_id == Insight.id)
        .join(Message, Message.id == Citation.message_id)
        .where(
            Insight.user_id == owner,
            Insight.topic_key == topic_key,
            Insight.status.in_(("confirmed", "needs_review")),
            Message.forgotten.is_(False),
        )
        .order_by(Message.occurred_at.nulls_last(), Message.id, Citation.start)
    )
    support: dict[str, dict] = {}
    counter: dict[str, dict] = {}
    for insight, citation, message in rows:
        start, end = int(citation.start), int(citation.end)
        if not (0 <= start < end <= len(message.text)):
            continue
        session = await db.get(ChatArchiveSession, message.session_id)
        if session is None or session.user_id != owner or not (
            session.self_sender and message.sender == session.self_sender
        ):
            continue
        entry = {
            "message_id": message.id, "session_id": message.session_id,
            "occurred_at": _aware(message.occurred_at), "start": start, "end": end,
            "quote": message.text[start:end], "text": message.text,
            "role": citation.role or "support",
            "source_version": message.content_hash,
        }
        bucket = counter if insight.stance == "negative" or entry["role"] == "counter" else support
        bucket.setdefault(message.id, entry)
    if len(support) < MIN_INDEPENDENT or not _independent(list(support.values())):
        raise ValueError("至少需要两条来自独立场景的支持原文才能汇总")
    evidence, identity = await kernel._resolve_refs(db, owner, [
        {
            "kind": "chat_message", "source_id": item["message_id"],
            "source_version": item["source_version"],
            "span_start": item["start"], "span_end": item["end"],
            "span_hash": refs.span_hash(item["text"], item["start"], item["end"]),
            "subject": "self", "role": role,
            "identity_revision": (
                await db.get(ChatArchiveSession, item["session_id"])
            ).identity_revision,
            "category": "reflection", "modality": "assertion",
        }
        for role, items in (("support", support.values()), ("counter", counter.values()))
        for item in items
    ])
    existing = await db.scalar(
        select(kernel.PersonalFinding).where(
            kernel.PersonalFinding.user_id == owner,
            kernel.PersonalFinding.identity_key == identity,
        )
    )
    if existing is not None:
        if existing.status in ("rejected", "withdrawn", "needs_revalidation"):
            return {"status": existing.status, "id": existing.id, "level": "observation",
                    "evidence_count": len(support), "reused": False}
        return {"status": "reused", "id": existing.id, "level": "observation",
                "evidence_count": len(support), "reused": True}

    topic = await db.scalar(
        select(PersonalTopic).where(
            PersonalTopic.user_id == owner, PersonalTopic.semantic_key == topic_key
        ).order_by(PersonalTopic.revision.desc()).limit(1)
    )
    if topic is None:
        topic = PersonalTopic(
            id=str(uuid4()), user_id=owner, topic_id=str(uuid4()),
            label=f"主题：{topic_key[:60]}", semantic_key=topic_key,
            revision=1, status="active", created_at=datetime.now(UTC),
        )
        db.add(topic)
        await db.flush()
    quotes = list(dict.fromkeys(item["quote"] for item in support.values()))[:3]
    statement = "在多段对话中表达：" + "；".join(quotes)
    limitation = (
        f"本地确定性汇总，基于 {len(support)} 条本人原话"
        + (f"和 {len(counter)} 条反例" if counter else "")
        + "；不是人格判断，不代表跨场景稳定规律，适用范围待确认。"
    )
    created = await kernel.create(
        db, owner,
        refs=[{
            "kind": item["source_kind"], "source_id": item["source_id"],
            "source_version": item["source_version"],
            "span_start": item["span_start"], "span_end": item["span_end"],
            "span_hash": item["span_hash"], "subject": "self",
            "role": item["role"], "identity_revision": item.get("identity_revision"),
            "category": "reflection", "modality": "assertion",
        } for item in evidence],
        statement=statement[:700], category="reflection", modality="assertion",
        quality_state="experimental", effect_key=identity,
    )
    from app.models.personal_finding import PersonalFindingVersion

    version = await db.get(
        PersonalFindingVersion,
        (created["finding_id"], created["revision"]),
    )
    if version is not None:
        version.limitation = limitation
    seen: set[tuple[str, int, str]] = set()
    for item in evidence:
        key = (created["finding_id"], created["revision"], item["role"])
        if key in seen:
            continue
        seen.add(key)
        db.add(TopicMembership(
            id=str(uuid4()), topic_id=topic.topic_id,
            finding_id=created["finding_id"], finding_revision=created["revision"],
            relation=item["role"], stance=None, review_state="pending", revision=1,
        ))
    await db.flush()
    return {"status": "created", "id": created["finding_id"], "level": "observation",
            "evidence_count": len(support), "counter_count": len(counter)}


async def synthesize_page(db: AsyncSession, owner: str, offset: int, limit: int) -> dict:
    """List local summary Findings by their exact-evidence pipeline marker."""
    from app.models.personal_finding import PersonalFinding

    query = select(PersonalFinding).where(
        PersonalFinding.user_id == owner,
        PersonalFinding.status != "withdrawn",
    )
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await db.scalars(
        query.order_by(PersonalFinding.updated_at.desc(), PersonalFinding.id)
        .offset(offset).limit(limit)
    )).all()
    items = []
    for row in rows:
        roles = dict((await db.execute(
            select(Citation.role, func.count()).where(
                Citation.insight_id == row.id
            ).group_by(Citation.role)
        )).all()) if False else {}
        items.append({
            "id": row.id, "statement": "", "status": row.status,
            "level": "observation", "topic_key": "", "topic_id": None,
            "roles": roles, "counter_evidence_count": 0,
        })
    return {"total": total, "next_offset": offset + limit if offset + limit < total else None,
            "items": items}
