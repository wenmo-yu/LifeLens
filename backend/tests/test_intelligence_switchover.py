"""M1.4 switchover: legacy chat candidates delegate to Finding; backfill is idempotent."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.chat_archive import (
    ChatArchiveMessage,
    ChatArchiveSession,
    ChatInsight,
    ChatInsightCitation,
)
from app.models.personal_finding import PersonalFinding, PersonalFindingVersion
from app.services.intelligence import migration

pytestmark = pytest.mark.asyncio
OWNER = "m1-switch-owner"


async def test_chat_candidate_delegates_to_finding(session_factory, monkeypatch):
    """The old analysis write path now produces an authoritative Finding too."""
    from app.services import chat_analysis

    async with session_factory() as db:
        sid = str(uuid4())
        db.add(ChatArchiveSession(
            id=sid, user_id=OWNER, account="acc", source_key="s1",
            title="t", kind="direct", platform="wechat",
            participants={}, self_sender="me", revision=1,
        ))
        mid = str(uuid4())
        text = "我比较喜欢上午学习。"
        db.add(ChatArchiveMessage(
            id=mid, session_id=sid, source_key="m1", sender="me",
            occurred_at=datetime.now(UTC), text=text, kind="text",
            stable_id=True, content_hash="h1", subject="self",
        ))
        await db.flush()


        payload = {"candidates": [{
            "kind": "preference", "message_id": mid, "quote": text,
        }]}
        values = chat_analysis.Extracted.model_validate(payload)
        message_map = {mid: await db.get(ChatArchiveMessage, mid)}
        run = type("Run", (), {"user_id": OWNER, "job_id": None})()
        await chat_analysis._store_unified_findings(db, run, values, message_map)
        findings = (await db.scalars(
            select(PersonalFinding).where(PersonalFinding.user_id == OWNER)
        )).all()
        assert len(findings) == 1
        assert findings[0].status == "needs_review"


async def test_backfill_idempotent_and_preserves_ids(session_factory):
    """Migrating legacy ChatInsight twice yields one Finding with stable mapping."""
    async with session_factory() as db:
        iid = str(uuid4())
        db.add(ChatInsight(
            id=iid, user_id=OWNER, run_id=str(uuid4()), identity="legacy-1",
            kind="preference", topic_key="learning", stance="positive",
            statement="我偏好上午学习。", limitation="", status="confirmed",
            level="self_report", revision=1, created_at=datetime.now(UTC), history=[],
        ))
        sid = str(uuid4())
        db.add(ChatArchiveSession(
            id=sid, user_id=OWNER, account="acc", source_key="s1",
            title="t", kind="direct", platform="wechat",
            participants={}, self_sender="me", revision=1,
        ))
        mid = str(uuid4())
        text = "我偏好上午学习。"
        db.add(ChatArchiveMessage(
            id=mid, session_id=sid, source_key="m1", sender="me",
            occurred_at=datetime.now(UTC), text=text, kind="text",
            stable_id=True, content_hash="h2", subject="self",
        ))
        await db.flush()
        db.add(ChatInsightCitation(
            insight_id=iid, message_id=mid, start=0, end=len(text), role="support",
            subject="self",
        ))
        await db.flush()

        first = await migration.migrate_chat_insights(db, OWNER)
        assert first["created"] == 1
        second = await migration.migrate_chat_insights(db, OWNER)
        assert second["created"] == 0 and second["reused"] == 1
        rows = (await db.scalars(
            select(PersonalFinding).where(PersonalFinding.user_id == OWNER)
        )).all()
        assert len(rows) == 1
        assert rows[0].status == "confirmed"


async def test_migration_pages_history_and_reconciles(session_factory):
    """Pagination, exact evidence, immutable history and integrity report."""
    async with session_factory() as db:
        sid = str(uuid4())
        db.add(ChatArchiveSession(
            id=sid, user_id=OWNER, account="acc", source_key="s1",
            title="t", kind="direct", platform="wechat",
            participants={}, self_sender="me", revision=1,
        ))
        for index in range(2):
            iid = str(uuid4())
            mid = str(uuid4())
            text = f"我第{index}次确认上午学习。"
            db.add(ChatArchiveMessage(
                id=mid, session_id=sid, source_key=f"m{index}", sender="me",
                occurred_at=datetime.now(UTC), text=text, kind="text",
                stable_id=True, content_hash=f"h{index}", subject="self",
            ))
            await db.flush()
            db.add(ChatInsight(
                id=iid, user_id=OWNER, run_id=str(uuid4()),
                identity=f"legacy-{index}", kind="preference", stance="positive",
                statement=text, limitation="", status="confirmed", level="self_report",
                revision=2, created_at=datetime.now(UTC),
                history=[{"status": "needs_review", "statement": text,
                          "known_at": datetime.now(UTC).isoformat()}],
            ))
            await db.flush()
            db.add(ChatInsightCitation(
                insight_id=iid, message_id=mid, start=0, end=len(text),
                role="support", subject="self",
            ))
            db.add(ChatInsight(
                id=str(uuid4()), user_id=OWNER, run_id=str(uuid4()),
                identity=f"invalid-{index}", kind="fact", statement="无证据",
                limitation="", status="confirmed", level="self_report", revision=1,
                created_at=datetime.now(UTC), history=[],
            ))
        await db.flush()

        page1 = await migration.migrate_chat_insights(db, OWNER, limit=2, offset=0)
        page2 = await migration.migrate_chat_insights(db, OWNER, limit=2, offset=2)
        again = await migration.migrate_chat_insights(db, OWNER, limit=2, offset=0)
        assert again["created"] == 0
        assert page1["created"] + page2["created"] == 2
        assert page1["quarantined"] + page2["quarantined"] == 2

        report = await migration.reconcile(db, OWNER)
        assert report["legacy_insights"] == 4
        assert report["migrated_findings"] == 2
        assert report["quarantined"] == 2
        assert report["balanced"] is True

        versions = (await db.scalars(
            select(PersonalFindingVersion).order_by(PersonalFindingVersion.revision)
        )).all()
        assert any(item.revision == 2 and item.known_to is not None for item in versions)
