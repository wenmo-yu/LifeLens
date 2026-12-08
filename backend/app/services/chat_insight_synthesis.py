"""Deterministic, evidence-bounded topic aggregation for chat insights.

This is an explicitly labelled local fallback, not semantic understanding.
Every conclusion keeps exact non-empty citation spans, roles and source
versions; support and counter evidence are never merged into one stance.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.conversations.archive import digest
from app.models.chat_archive import ChatArchiveMessage as Message
from app.models.chat_archive import ChatInsight as Insight
from app.models.chat_archive import ChatInsightCitation as Citation
from app.models.chat_archive import ChatInsightTopic as Topic
from app.models.chat_archive import ChatInsightTopicMembership as Membership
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
        start, end = citation.start, citation.end
        if not (0 <= start < end <= len(message.text)):
            continue
        entry = {
            "message_id": message.id, "session_id": message.session_id,
            "occurred_at": _aware(message.occurred_at), "start": start, "end": end,
            "quote": message.text[start:end], "role": citation.role or "support",
            "source_version": message.content_hash,
        }
        bucket = counter if insight.stance == "negative" or entry["role"] == "counter" else support
        bucket.setdefault(message.id, entry)
    if len(support) < MIN_INDEPENDENT or not _independent(list(support.values())):
        raise ValueError("至少需要两条来自独立场景的支持原文才能汇总")
    identity = digest(
        PIPELINE, owner, topic_key,
        sorted((item["message_id"], item["start"], item["end"]) for item in support.values()),
        sorted((item["message_id"], item["start"], item["end"]) for item in counter.values()),
    )
    existing = await db.scalar(
        select(Insight).where(Insight.user_id == owner, Insight.identity == identity)
    )
    if existing is not None:
        if existing.status in ("rejected", "withdrawn", "needs_revalidation"):
            return {"status": existing.status, "id": existing.id, "level": existing.level,
                    "evidence_count": len(support), "reused": False}
        return {"status": "reused", "id": existing.id, "level": existing.level,
                "evidence_count": len(support), "reused": True}
    topic = await db.scalar(
        select(Topic).where(Topic.user_id == owner, Topic.semantic_key == topic_key)
        .order_by(Topic.revision.desc()).limit(1)
    )
    if topic is None:
        topic = Topic(
            id=str(uuid4()), user_id=owner, topic_id=str(uuid4()),
            label=f"主题：{topic_key[:60]}", semantic_key=topic_key,
            revision=1, created_at=datetime.now(UTC),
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
    observed = [item["occurred_at"] for item in [*support.values(), *counter.values()]
                if item["occurred_at"]]
    row = Insight(
        id=str(uuid4()), user_id=owner,
        run_id=await db.scalar(
            select(Insight.run_id).where(Insight.topic_key == topic_key, Insight.user_id == owner)
        ) or "",
        identity=identity, kind="observation", topic_key=topic_key,
        statement=statement[:700], limitation=limitation, status="needs_review",
        level="observation", semantic_level="observation", confidence_band="unverified",
        temporal_scope="仅限所选片段", scene_scope="独立场景",
        observed_from=min(observed, default=None), observed_to=max(observed, default=None),
        last_supported_at=max(observed, default=datetime.now(UTC)),
        evidence_revision=1, counter_evidence_count=len(counter), revision=1,
        claim_id=None, targets=[], history=[], created_at=datetime.now(UTC),
        source_manifest_hash=identity, topic_id=topic.topic_id,
    )
    db.add(row)
    await db.flush()
    seen_memberships: set[tuple[str, str]] = set()
    for item in [*support.values(), *counter.values()]:
        db.add(Citation(
            insight_id=row.id, message_id=item["message_id"], start=item["start"],
            end=item["end"], role=item["role"],
            source_version=item["source_version"], subject="self",
            span_hash=digest(item["quote"], item["start"], item["end"]),
        ))
        membership_key = (row.id, item["role"])
        if membership_key not in seen_memberships:
            seen_memberships.add(membership_key)
            db.add(Membership(
                topic_id=topic.topic_id, insight_id=row.id, relation=item["role"],
                confidence="unverified", review_state="pending", revision=1,
            ))
    await db.flush()
    return {"status": "created", "id": row.id, "level": row.level,
            "evidence_count": len(support), "counter_count": len(counter)}


async def synthesize_page(db: AsyncSession, owner: str, offset: int, limit: int) -> dict:
    query = select(Insight).where(
        Insight.user_id == owner, Insight.level == "observation",
        Insight.status != "withdrawn",
    )
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await db.scalars(
        query.order_by(Insight.created_at.desc(), Insight.id).offset(offset).limit(limit)
    )).all()
    items = []
    for row in rows:
        roles = dict((await db.execute(
            select(Citation.role, func.count()).where(Citation.insight_id == row.id)
            .group_by(Citation.role)
        )).all())
        items.append({
            "id": row.id, "statement": row.statement, "status": row.status,
            "level": row.level, "topic_key": row.topic_key,
            "topic_id": row.topic_id, "roles": roles,
            "counter_evidence_count": row.counter_evidence_count,
        })
    return {"total": total, "next_offset": offset + limit if offset + limit < total else None,
            "items": items}
