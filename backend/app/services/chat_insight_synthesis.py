"""Deterministic, evidence-bounded topic aggregation for chat insights.

This layer never invents a conclusion. It groups already-quoted self reports that
share an explicit topic key and requires at least two independent messages before
creating a reviewable observation. Language generation by a model remains a
separate, capability-gated concern.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.conversations.archive import digest
from app.models.chat_archive import ChatArchiveMessage as Message
from app.models.chat_archive import ChatInsight as Insight
from app.models.chat_archive import ChatInsightCitation as Citation
from app.runtime.store import check_write_scope

MIN_MESSAGES = 2


async def synthesize_topic(db: AsyncSession, owner: str, topic_key: str) -> dict:
    await check_write_scope(db, owner)
    rows = await db.execute(
        select(Insight, Message.id, Message.occurred_at)
        .join(Citation, Citation.insight_id == Insight.id)
        .join(Message, Message.id == Citation.message_id)
        .where(
            Insight.user_id == owner,
            Insight.topic_key == topic_key,
            Insight.status.in_(("confirmed", "needs_review")),
            Insight.level == "self_report",
            Message.forgotten.is_(False),
        )
        .order_by(Message.occurred_at.nulls_last(), Message.id)
    )
    messages: dict[str, datetime | None] = {}
    representatives: list[str] = []
    for insight, message_id, occurred in rows:
        messages.setdefault(message_id, occurred)
        if len(representatives) < 2:
            representatives.append(insight.statement[:120])
    if len(messages) < MIN_MESSAGES:
        raise ValueError("该主题至少需要两条独立原文才能汇总")
    identity = digest("synthesis", owner, topic_key, sorted(messages))
    existing = await db.scalar(
        select(Insight).where(Insight.user_id == owner, Insight.identity == identity)
    )
    if existing is not None:
        return {
            "status": "reused",
            "id": existing.id,
            "level": existing.level,
            "evidence_count": len(messages),
        }
    statement = "在多段对话中反复表达：" + "；".join(dict.fromkeys(representatives))
    row = Insight(
        id=str(uuid4()),
        user_id=owner,
        run_id=(
            await db.scalar(
                select(Insight.run_id).where(
                    Insight.topic_key == topic_key, Insight.user_id == owner
                )
            )
        )
        or "",
        identity=identity,
        kind="observation",
        topic_key=topic_key,
        stance=None,
        statement=statement[:700],
        limitation=(
            f"本地确定性汇总，基于 {len(messages)} 条本人原话；"
            "不是人格判断，不代表跨场景稳定规律，适用范围待确认。"
        ),
        status="needs_review",
        level="observation",
        temporal_scope="仅限所选片段",
        scene_scope="所选聊天片段",
        observed_from=min((value for value in messages.values() if value), default=None),
        observed_to=max((value for value in messages.values() if value), default=None),
        last_supported_at=datetime.now(UTC),
        evidence_revision=1,
        counter_evidence_count=0,
        revision=1,
        claim_id=None,
        targets=[],
        history=[],
        created_at=datetime.now(UTC),
    )
    db.add(row)
    await db.flush()
    for message_id in messages:
        db.add(
            Citation(
                insight_id=row.id,
                message_id=message_id,
                start=0,
                end=0,
                role="support",
            )
        )
    await db.flush()
    return {"status": "created", "id": row.id, "level": row.level, "evidence_count": len(messages)}


async def synthesize_page(db: AsyncSession, owner: str, offset: int, limit: int) -> dict:
    total = (
        await db.scalar(
            select(func.count()).where(Insight.user_id == owner, Insight.level == "observation")
        )
        or 0
    )
    rows = await db.scalars(
        select(Insight)
        .where(Insight.user_id == owner, Insight.level == "observation")
        .order_by(Insight.created_at.desc(), Insight.id)
        .offset(offset)
        .limit(limit)
    )
    return {
        "total": total,
        "next_offset": offset + limit if offset + limit < total else None,
        "items": [
            {
                "id": row.id,
                "statement": row.statement,
                "status": row.status,
                "level": row.level,
                "topic_key": row.topic_key,
            }
            for row in rows
        ],
    }
