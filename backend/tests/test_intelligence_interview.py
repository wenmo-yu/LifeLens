"""J3/K29 evidence-driven interview candidates (delegated to unified Finding authority)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_finding import (
    FindingCitation,
    PersonalFinding,
    PersonalFindingVersion,
    TopicMembership,
)
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services import intelligence_interview as interview
from app.services.intelligence import findings as kernel
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio


async def _record_ref(db, owner: str, text: str) -> dict:
    record_id = str(uuid4())
    db.add(PersonalRecord(
        id=record_id, user_id=owner, request_key=str(uuid4()),
        recorded_at=datetime.now(UTC), revision=1,
    ))
    db.add(PersonalRecordVersion(
        record_id=record_id, revision=1, body=text,
        event_date=date(2026, 9, 8), source_note="self_note",
    ))
    await db.flush()
    return {
        "kind": "record", "source_id": record_id, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support", "category": "self_report",
    }


async def _finding(db, owner: str, text: str, *, status: str = "confirmed",
                   topic: str = "self_report"):
    created = await kernel.create(
        db, owner, refs=[await _record_ref(db, owner, text)], statement=text,
        category="self_report", modality="assertion",
    )
    finding = await db.get(PersonalFinding, created["finding_id"], populate_existing=True)
    finding.status = status
    version = await db.get(
        PersonalFindingVersion, (finding.id, finding.current_revision),
    )
    version.topic_id = topic
    await db.flush()
    return finding.id, version


async def test_candidates_driven_by_conflict_stale_and_missing_source(session_factory):
    async with session_factory() as db:
        owner = "s8-j3-candidates"
        now = datetime.now(UTC)
        old_a, _ = await _finding(db, owner, "我不喜欢上午学习。")
        old_b, _ = await _finding(db, owner, "我不喜欢上午学习")
        # Move both under the same explicit topic so the pair is compared.
        for finding_id in (old_a, old_b):
            db.add(TopicMembership(
                id=str(uuid4()), topic_id="conflict_topic", finding_id=finding_id,
                finding_revision=1, relation="support", stance=None,
                review_state="pending", revision=2,
            ))
        stale_id, stale_version = await _finding(db, owner, "去年偏好晨跑。")
        stale_version.known_from = now - timedelta(days=400)
        db.add(TopicMembership(
            id=str(uuid4()), topic_id="stale_topic", finding_id=stale_id,
            finding_revision=1, relation="support", stance=None,
            review_state="pending", revision=2,
        ))
        no_source_id, _ = await _finding(db, owner, "我大概喜欢阅读。")
        db.add(TopicMembership(
            id=str(uuid4()), topic_id="no_source_topic", finding_id=no_source_id,
            finding_revision=1, relation="support", stance=None,
            review_state="pending", revision=2,
        ))
        citations = list(await db.scalars(
            select(FindingCitation).where(FindingCitation.finding_id == no_source_id)
        ))
        for item in citations:
            await db.delete(item)
        await db.flush()

        page = await interview.question_candidates(db, owner, limit=50)
        assert page["level"] == "local_aggregation"
        assert page["is_semantic_synthesis"] is False
        by_topic: dict[str, list[dict]] = {}
        for item in page["candidates"]:
            by_topic.setdefault(item["topic_key"], []).append(item)
        assert any(item["trigger"] in {"conflict", "unresolved"}
                   for item in by_topic["conflict_topic"])
        assert any(item["trigger"] == "stale_evidence"
                   for item in by_topic["stale_topic"])
        assert any(item["trigger"] == "no_precise_source"
                   for item in by_topic.get("no_source_topic", []))
        for item in page["candidates"]:
            assert item["question_version"] == 1
            assert item["pipeline"]
            assert item["question_id"]
            assert item["prompt"]


async def test_candidates_exclude_non_confirmed_and_bind_current_revision(session_factory):
    async with session_factory() as db:
        owner = "s8-j3-scope"
        confirmed_id, _ = await _finding(db, owner, "确认过的自述。")
        pending_id, _ = await _finding(db, owner, "待确认的自述。", status="needs_review")
        page = await interview.question_candidates(db, owner, limit=20)
        finding_ids = {fid for item in page["candidates"] for fid in item["finding_ids"]}
        assert confirmed_id in finding_ids
        assert pending_id not in finding_ids
        matching = [
            item for item in page["candidates"] if confirmed_id in item["finding_ids"]
        ]
        assert matching
        assert all(item["topic_key"] == "self_report" for item in matching)
        assert all(item["cognition_revision"] == 1 for item in matching)
        assert all(item["binding"]["finding_revisions"] for item in matching)
