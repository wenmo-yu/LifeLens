"""J2/K29 topic timeline facade over the unified Finding/TopicMembership authority."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_finding import (
    FindingCitation,
    PersonalFinding,
    PersonalFindingVersion,
)
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services import intelligence_topics as topics
from app.services.intelligence import findings as kernel
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio


async def _finding(db, owner: str, text: str, *, topic: str | None,
                   known_from: datetime | None = None, status: str = "confirmed",
                   valid_from: date | None = None, evidence: bool = True) -> str:
    record_id = str(uuid4())
    db.add(PersonalRecord(
        id=record_id, user_id=owner, request_key=str(uuid4()),
        recorded_at=known_from or datetime.now(UTC), revision=1,
    ))
    db.add(PersonalRecordVersion(
        record_id=record_id, revision=1, body=text,
        event_date=valid_from or date(2026, 9, 8), source_note="self_note",
    ))
    await db.flush()
    ref = {
        "kind": "record", "source_id": record_id, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support", "category": "self_report",
        "valid_from": valid_from,
        "date_precision": "day" if valid_from else "unknown",
    }
    created = await kernel.create(
        db, owner, refs=[ref], statement=text,
        category="self_report", modality="assertion",
    )
    finding = await db.get(PersonalFinding, created["finding_id"], populate_existing=True)
    finding.status = status
    version = await db.get(PersonalFindingVersion, (finding.id, finding.current_revision))
    if known_from is not None:
        version.known_from = known_from
    if valid_from is not None:
        version.valid_from = valid_from
        version.date_precision = "day"
    if not evidence:
        citations = list(await db.scalars(
            select(FindingCitation).where(FindingCitation.finding_id == finding.id)
        ))
        for item in citations:
            await db.delete(item)
    if topic is not None:
        from app.models.personal_finding import TopicMembership
        db.add(TopicMembership(
            id=str(uuid4()), topic_id=topic, finding_id=finding.id,
            finding_revision=finding.current_revision, relation="support",
            stance=None, review_state="pending", revision=10,
        ))
    await db.flush()
    return finding.id


async def test_topic_timeline_orders_versions_and_separates_counter(session_factory):
    async with session_factory() as db:
        owner = "s8-j2-timeline"
        now = datetime.now(UTC)
        await _finding(
            db, owner, "我更喜欢上午学习。", topic="learning_time",
            known_from=now - timedelta(days=60), valid_from=date(2026, 9, 1),
        )
        await _finding(
            db, owner, "工作日早晨忙，现在晚上学习更合适。", topic="learning_time",
            known_from=now - timedelta(days=10), valid_from=date(2026, 10, 12),
        )
        await _finding(
            db, owner, "我对天文摄影感兴趣。", topic="reading_interest",
            known_from=now - timedelta(days=60), valid_from=date(2026, 9, 20),
        )
        page = await topics.topic_timeline(db, owner, limit=20)
        assert page["level"] == "local_aggregation"
        assert page["is_semantic_synthesis"] is False
        by_key = {topic["topic_key"]: topic for topic in page["topics"]}
        entries = by_key["learning_time"]["entries"]
        assert [item["statement"] for item in entries] == [
            "我更喜欢上午学习。", "工作日早晨忙，现在晚上学习更合适。",
        ]
        assert entries[1]["counter"][0]["statement"] == "我更喜欢上午学习。"
        assert entries[1]["support"] and entries[1]["support"][0].startswith("record:")
        assert entries[1]["scope"]["valid_from"] == "2026-10-12"
        assert entries[1]["scope"]["date_precision"] == "day"
        assert "current_applicability_unknown" in entries[1]["unknowns"]
        assert "reading_interest" in by_key


async def test_topic_timeline_excludes_withdrawn_and_cross_owner(session_factory):
    async with session_factory() as db:
        owner, other = "s8-j2-owner", "s8-j2-other"
        await _finding(db, owner, "已确认的自述。", topic="topic_ok")
        await _finding(db, owner, "已拒绝的自述。", topic="topic_rejected",
                       status="rejected")
        await _finding(db, other, "其他账号自述。", topic="topic_foreign")
        page = await topics.topic_timeline(db, owner, limit=20)
        keys = {topic["topic_key"] for topic in page["topics"]}
        assert "topic_ok" in keys
        assert "topic_rejected" not in keys
        assert "topic_foreign" not in keys


async def test_topic_timeline_paginates_and_marks_unknowns(session_factory):
    async with session_factory() as db:
        owner = "s8-j2-page"
        for index in range(3):
            await _finding(
                db, owner, f"自述内容 {index}。", topic=f"topic_{index}",
                evidence=index != 0,
            )
        first = await topics.topic_timeline(db, owner, limit=2)
        assert len(first["topics"]) == 2
        assert first["next_offset"] == 2
        second = await topics.topic_timeline(db, owner, limit=2, offset=2)
        assert len(second["topics"]) == 1
        assert second["next_offset"] is None
        no_source = next(
            item for item in first["topics"] if item["topic_key"] == "topic_0"
        )["entries"][0]
        assert "no_precise_source" in no_source["unknowns"]
        assert "time_unknown" in no_source["unknowns"]
