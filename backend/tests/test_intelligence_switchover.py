"""M1.4 switchover: legacy chat candidates delegate to Finding; backfill is idempotent."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.chat_archive import (
    ChatAnalysisRun,
    ChatAnalysisShard,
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


async def test_upgrade_flow_backfills_reconciles_and_retires(session_factory):
    """The explicit upgrade command closes the whole M1 cutover in one transaction."""

    async with session_factory() as db:
        sid = str(uuid4())
        db.add(ChatArchiveSession(
            id=sid, user_id=OWNER, account="acc", source_key="upgrade-1",
            title="t", kind="direct", platform="wechat",
            participants={}, self_sender="me", revision=1,
        ))
        await db.flush()
        run_id = str(uuid4())
        now = datetime.now(UTC)
        db.add(ChatAnalysisRun(
            id=run_id, user_id=OWNER, session_id=sid, request_key=str(uuid4()),
            fingerprint="fp", target={}, selection={}, status="queued",
            expires_at=now, created_at=now, budget=100, charged=0,
            prompt_tokens=0, completion_tokens=0, unknown_usage=0,
            shard_count=1, error=None,
        ))
        mid = str(uuid4())
        text = "我在升级演练中确认上午学习。"
        db.add(ChatArchiveMessage(
            id=mid, session_id=sid, source_key="upgrade-message", sender="me",
            occurred_at=now, text=text, kind="text", stable_id=True,
            content_hash="upgrade-hash", subject="self",
        ))
        await db.flush()
        db.add(ChatInsight(
            id=str(uuid4()), user_id=OWNER, run_id=run_id, identity="upgrade-insight",
            kind="preference", statement=text, limitation="", status="confirmed",
            level="self_report", revision=1, created_at=now, history=[],
        ))
        await db.flush()
        db.add(ChatInsightCitation(
            insight_id=(await db.scalars(
                select(ChatInsight.id).where(ChatInsight.identity == "upgrade-insight")
            )).one(),
            message_id=mid, start=0, end=len(text), role="support", subject="self",
        ))
        db.add(ChatAnalysisShard(
            run_id=run_id, position=0, message_ids=[mid], stage="extract",
            reserve=100, status="queued", attempts=0, lease=None,
            lease_until=None, error=None,
        ))
        await db.flush()

        result = await migration.run_upgrade(db, OWNER, batch=1)
        assert result["migration"]["created"] == 1
        assert result["reconcile"]["balanced"] is True
        assert result["legacy_runs_retired"] == 1

        run = await db.get(ChatAnalysisRun, run_id)
        assert run is not None and run.status == "requires_reauthorize"
        shard = await db.get(ChatAnalysisShard, (run_id, 0))
        assert shard is not None and shard.status == "cancelled"
        second = await migration.run_upgrade(db, OWNER, batch=1)
        assert second == {
            "migration": {
                "insights": 1, "created": 0, "reused": 1,
                "citations": 0, "quarantined": 0, "pages": 2,
            },
            "knowledge_provenance": result["knowledge_provenance"],
            "advice_receipts": result["advice_receipts"],
            "legacy_authority": result["legacy_authority"],
            "reflection_sources": result["reflection_sources"],
            "plan_authority": result["plan_authority"],
            "reconcile": result["reconcile"],
            "legacy_runs_retired": 0,
            "owner_state": result["owner_state"],
        }
        assert second["owner_state"]["status"] == "ready"
        assert second["owner_state"]["ready"] is True
        assert second["plan_authority"]["plans"] == 0
