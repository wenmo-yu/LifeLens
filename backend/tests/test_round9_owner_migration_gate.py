"""Round-9 regressions: K27/F9 owner migration state gate.

Unmigrated owners may read legacy history but must not create new-authority
Job/Agent/Finding writes; new owners are ready immediately without waiting for
other owners; startup reconciliation and the explicit upgrade entry persist the
owner state and retire legacy runs only when reconciliation balances.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.chat_archive import (
    ChatAnalysisRun,
    ChatArchiveMessage,
    ChatArchiveSession,
    ChatInsight,
    ChatInsightCitation,
)
from app.models.owner_migration import OwnerMigrationState
from app.models.personal_finding import PersonalFinding
from app.models.run import AgentRun
from app.runtime.agent import store
from app.services import personal_planning as planning
from app.services import personal_record as records
from app.services.intelligence import (
    analysis,
    migration,
    synthesis,
)
from app.services.intelligence import (
    findings as kernel,
)

pytestmark = pytest.mark.asyncio
OWNER = "round9-owner"
NOW = datetime.now(UTC)


async def _legacy_insight(
    db, owner: str, *, cited: bool = True, run_id: str | None = None,
) -> tuple[str, str]:
    sid = str(uuid4())
    db.add(ChatArchiveSession(
        id=sid, user_id=owner, account="acc", source_key=f"s-{uuid4()}",
        title="t", kind="direct", platform="wechat", participants={},
        self_sender="me", revision=1,
    ))
    await db.flush()
    mid = str(uuid4())
    text = f"我偏好上午学习 {uuid4().hex[:6]}"
    db.add(ChatArchiveMessage(
        id=mid, session_id=sid, source_key=f"m-{uuid4()}", sender="me",
        occurred_at=NOW, text=text, kind="text", stable_id=True,
        content_hash=f"h-{uuid4()}", subject="self",
    ))
    iid = str(uuid4())
    db.add(ChatInsight(
        id=iid, user_id=owner, run_id=run_id or str(uuid4()),
        identity=f"legacy-{uuid4()}", kind="preference", topic_key="learning",
        stance="positive", statement=text, limitation="", status="confirmed",
        level="self_report", revision=1, created_at=NOW, history=[],
    ))
    await db.flush()
    if cited:
        db.add(ChatInsightCitation(
            insight_id=iid, message_id=mid, start=0, end=len(text),
            role="support", subject="self",
        ))
    await db.flush()
    return iid, mid


async def _legacy_run(db, owner: str, sid: str | None = None) -> str:
    from app.models.chat_archive import ChatArchiveSession as SessionModel

    session_id = sid or str(uuid4())
    if await db.get(SessionModel, session_id) is None:
        db.add(SessionModel(
            id=session_id, user_id=owner, account="acc", source_key=f"rs-{uuid4()}",
            title="t", kind="direct", platform="wechat", participants={},
            self_sender="me", revision=1,
        ))
        await db.flush()
    run_id = str(uuid4())
    db.add(ChatAnalysisRun(
        id=run_id, user_id=owner, session_id=session_id, request_key=str(uuid4()),
        fingerprint="fp", target={}, selection={}, status="queued",
        expires_at=NOW, created_at=NOW, budget=100, charged=0,
        prompt_tokens=0, completion_tokens=0, unknown_usage=0,
        shard_count=1, error=None,
    ))
    await db.flush()
    return run_id


async def test_new_owner_is_ready_immediately_without_waiting(session_factory):
    async with session_factory.begin() as db:
        state = await migration.require_owner_ready(db, "fresh-owner")
        assert state["ready"] is True
        assert state["reason"] == "new_owner_no_legacy"
        row = await db.get(OwnerMigrationState, "fresh-owner")
        assert row is not None and row.status == "ready"
        assert row.step == migration.OWNER_STATE_STEP

        # A different owner's pending legacy data does not block this new user.
        await _legacy_insight(db, OWNER, cited=True)
        assert (
            await migration.owner_migration_status(db, OWNER)
        )["status"] == migration.OWNER_PENDING
        assert (
            await migration.owner_migration_status(db, "fresh-owner")
        )["ready"] is True


async def test_legacy_owner_is_fenced_until_upgrade_then_writes(session_factory):
    async with session_factory.begin() as db:
        await _legacy_insight(db, OWNER, cited=True)
        state = await migration.owner_migration_status(db, OWNER)
        assert state["status"] == migration.OWNER_PENDING
        assert state["ready"] is False
        with pytest.raises(migration.OwnerMigrationRequired):
            await migration.require_owner_ready(db, OWNER)

        # Legacy history stays readable (row and reconcile are untouched).
        report = await migration.reconcile(db, OWNER)
        assert report["legacy_insights"] == 1
        row = await db.scalar(select(ChatInsight).where(ChatInsight.user_id == OWNER))
        assert row is not None and row.statement.startswith("我偏好上午学习")

        # New-authority producers are fenced for the pending owner.
        text = "记录内容：今天状态不错"
        record = await records.create_record(
            db, OWNER, str(uuid4()), records.RecordInput(body=text),
        )
        ref = {
            "kind": "record", "source_id": str(record.id), "source_version": "1",
            "span_start": 0, "span_end": len(text),
            "span_hash": kernel.source_refs.span_hash(text, 0, len(text)),
            "subject": "self", "role": "support", "category": "self_report",
            "modality": "assertion",
        }
        with pytest.raises(kernel.FindingError):
            await kernel.create(
                db, OWNER, refs=[ref], statement="我状态不错",
                category="self_report", modality="assertion",
                quality_state="validated",
            )
        with pytest.raises(analysis.AnalysisError):
            await analysis.preview(db, OWNER, refs=[], level="L1", target={})
        with pytest.raises(synthesis.SynthesisError):
            await synthesis.authorization_preview(db, OWNER, "topic", target={})
        with pytest.raises(planning.PlanConflict):
            await planning.save_draft(db, OWNER, planning.PlanInput(
                request_key=uuid4(), week_start=NOW.date(), goal_ids=[],
                actions=[], revisions=planning.PlanRevisions(
                    capacity_revision=0, ledger_revision=0,
                ),
            ))

        # The explicit upgrade entry classifies, balances and marks ready.
        result = await migration.run_upgrade(db, OWNER, batch=50)
        assert result["reconcile"]["balanced"] is True
        assert result["owner_state"]["status"] == "ready"
        assert result["owner_state"]["ready"] is True
        stored = await db.get(OwnerMigrationState, OWNER, populate_existing=True)
        assert stored is not None and stored.status == "ready"

        made = await kernel.create(
            db, OWNER, refs=[ref], statement="我状态不错",
            category="self_report", modality="assertion", quality_state="validated",
        )
        assert made["finding_id"]
        finding = await db.get(PersonalFinding, made["finding_id"])
        assert finding is not None


async def test_startup_reconcile_marks_ready_and_retires_only_migrated(
    session_factory,
):
    async with session_factory.begin() as db:
        iid, _ = await _legacy_insight(db, "owner-a", cited=True)
        # Attach the legacy run to the same session as the insight message.
        message = await db.scalar(
            select(ChatArchiveMessage).where(
                ChatArchiveMessage.id == (
                    await db.scalar(
                        select(ChatInsightCitation.message_id).where(
                            ChatInsightCitation.insight_id == iid
                        )
                    )
                )
            )
        )
        assert message is not None
        run_a = await _legacy_run(db, "owner-a", message.session_id)
        await _legacy_insight(db, "owner-b", cited=True)
        run_b = await _legacy_run(db, "owner-b")

        first = await migration.reconcile_owner_states(db)
        assert "owner-a" in first["pending"] and "owner-b" in first["pending"]
        assert first["ready"] == []
        assert (await db.get(ChatAnalysisRun, run_a)).status == "queued"
        assert (await db.get(ChatAnalysisRun, run_b)).status == "queued"
        assert (await db.get(OwnerMigrationState, "owner-a")).status == "pending"

        # Manual backfill for owner-a (without run_upgrade) satisfies reconcile;
        # startup then marks it ready and retires only its legacy run.
        await migration.migrate_all(db, "owner-a", batch=50)
        second = await migration.reconcile_owner_states(db)
        assert "owner-a" in second["ready"]
        assert "owner-b" in second["pending"]
        assert second["retired"].get("owner-a") == 1
        assert (await db.get(ChatAnalysisRun, run_a)).status == "requires_reauthorize"
        assert (await db.get(ChatAnalysisRun, run_b)).status == "queued"
        assert (await db.get(OwnerMigrationState, "owner-a")).status == "ready"
        assert (await db.get(OwnerMigrationState, "owner-b")).status == "pending"


async def test_stale_step_state_is_recomputed_and_failed_rows_stay_fenced(
    session_factory,
):
    async with session_factory.begin() as db:
        await _legacy_insight(db, OWNER, cited=True)
        db.add(OwnerMigrationState(
            owner_id=OWNER, step="older-step", status="ready",
            reason="legacy", report={}, created_at=NOW, updated_at=NOW,
        ))
        await db.flush()
        # An old-step ready row is stale and cannot bypass the current gate.
        state = await migration.owner_migration_status(db, OWNER)
        assert state["ready"] is False
        assert state["status"] == migration.OWNER_PENDING


async def test_failed_upgrade_persists_blocked_state_and_retry_recovers(
    session_factory, monkeypatch,
):
    async with session_factory() as db:
        await _legacy_insight(db, OWNER, cited=True)
        original = migration.reconcile
        calls = {"n": 0}

        async def broken(db_arg, owner):
            calls["n"] += 1
            report = await original(db_arg, owner)
            if calls["n"] == 1:
                return {**report, "balanced": False}
            return report

        monkeypatch.setattr(migration, "reconcile", broken)
        with pytest.raises(RuntimeError):
            await migration.run_upgrade(db, OWNER, batch=50)
        await db.commit()
        row = await db.get(OwnerMigrationState, OWNER, populate_existing=True)
        assert row is not None and row.status == migration.OWNER_FAILED
        with pytest.raises(migration.OwnerMigrationRequired):
            await migration.require_owner_ready(db, OWNER)

        result = await migration.run_upgrade(db, OWNER, batch=50)
        await db.commit()
        assert result["owner_state"]["status"] == "ready"
        row = await db.get(OwnerMigrationState, OWNER, populate_existing=True)
        assert row is not None and row.status == "ready"


async def test_agent_personal_turn_is_fenced_for_pending_owner(session_factory):
    async with session_factory.begin() as db:
        await _legacy_insight(db, OWNER, cited=True)
        record = await store.create_session(db, user_id=OWNER, title="会话")
        with pytest.raises(store.AgentConflict):
            await store.submit_turn(
                db, user_id=OWNER, session_id=record.id, text="帮我看看",
                token_id=None, request_key=str(uuid4()),
                personal_selection={"claim_ids": ["x"]},
                personal_fingerprint="f" * 64,
            )
        # A run queued before the fence is not claimed; it fails closed.
        run_id = str(uuid4())
        db.add(AgentRun(
            id=run_id, user_id=OWNER, operation="agent_turn",
            executor_kind="agent", session_id=record.id,
            request_key=str(uuid4()), request_hash="h" * 64, status="queued",
            payload={
                "session_id": record.id, "text": "old", "personal_selection": {"claim_ids": ["x"]},
            },
        ))
        await db.flush()
    async with session_factory.begin() as db:
        claimed = await store.claim_agent_run(db, owner="sched", max_running=2)
        assert claimed is None
        run = await db.get(AgentRun, run_id, populate_existing=True)
        assert run is not None
        assert run.status == "failed"
        assert run.error_code == "owner_migration_required"
