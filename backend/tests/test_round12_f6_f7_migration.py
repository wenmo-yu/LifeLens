"""Round-12 regressions: F6 Advice receipts and F7 legacy authority retirement.

F6: legacy plan Advice receipts/tasks are only trusted when traceable to a real
server-side record; everything else is explicitly marked legacy_unknown and a
client dict can never masquerade as a verified model receipt.

F7: Job/Unit/Attempt/AgentRun rows that predate the frozen outbound contract are
audited; unsent authorisations are retired (never replayed), dispatched/settled
fee history is preserved, and legacy personal-selection Agent runs fail closed.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.agent import AgentSession
from app.models.intelligence_job import (
    IntelligenceAttempt,
    IntelligenceJob,
    IntelligenceUnit,
)
from app.models.personal_planning import (
    PersonalDecisionModelTask,
    PersonalPlan,
)
from app.models.run import AgentRun
from app.services import personal_model
from app.services.intelligence import action_drafts, migration, worker

pytestmark = pytest.mark.asyncio
OWNER = "round12-f6f7-owner"
NOW = datetime.now(UTC)
WEEK = date(2026, 12, 14)


async def _plan(db, auth: dict) -> str:
    identifier = str(uuid4())
    db.add(PersonalPlan(
        id=identifier, user_id=OWNER, request_key=str(uuid4()),
        logical_key=identifier, week_start=WEEK, revision=1, status="draft",
        goal_ids=[], actions=[{
            "id": str(uuid4()), "title": "行动", "goal_ids": [],
            "planned_minutes": 30, "week_start": WEEK.isoformat(),
            "depends_on": [], "due_date": None, "origin": "model",
        }],
        input_revision_set={
            "capacity_revision": 1, "ledger_revision": 0, "goal_revisions": {},
            "evidence_version": "1", "provenance": "derived",
            "evidence_refs": [{
                "kind": "goal", "source_id": "g-default", "source_version": "1",
            }],
            **auth,
        },
        feasibility="feasible", created_at=NOW, was_activated=False,
    ))
    await db.flush()
    return identifier


async def _task(db, **fields) -> PersonalDecisionModelTask:
    task = PersonalDecisionModelTask(
        user_id=OWNER, id=fields.pop("id", str(uuid4())),
        actor_token_id="token", decision_id=str(uuid4()),
        decision_revision=1, fingerprint=fields.pop("fingerprint", "t" * 64),
        authorization=fields.pop("authorization", {}),
        status=fields.pop("status", "completed"),
        expires_at=fields.pop("expires_at", NOW + timedelta(hours=1)),
        created_at=fields.pop("created_at", NOW),
        operation=fields.pop("operation", "personal.advice"),
        selection=fields.pop("selection", None),
        usage=fields.pop("usage", None),
    )
    for key, value in fields.items():
        setattr(task, key, value)
    db.add(task)
    await db.flush()
    return task


def _run(db, *, operation: str = "agent_turn", status: str = "succeeded",
         payload: dict | None = None, result: dict | None = None) -> AgentRun:
    session = AgentSession(
        id=str(uuid4()), user_id=OWNER, title="会话", workspace_id="default",
    )
    db.add(session)
    run = AgentRun(
        id=str(uuid4()), user_id=OWNER, actor_token_id="token",
        operation=operation, executor_kind="agent", session_id=session.id,
        request_key=str(uuid4()), request_hash="r" * 64,
        payload=payload or {}, result=result, status=status,
    )
    db.add(run)
    return run


async def _legacy_job(
    db, *, execution_state: str, unit_status: str,
    attempt: tuple[str, str] | None = None, marker: str = "legacy",
) -> tuple[str, str | None]:
    job_id = str(uuid4())
    job = IntelligenceJob(
        id=job_id, user_id=OWNER, request_key=str(uuid4()),
        fingerprint=marker * 8, authorization_fingerprint=marker * 8,
        level="L1", operation="extraction", mode="extraction", purpose="self",
        target_fingerprint="r" * 64, target_snapshot={},
        manifest_hash="m" * 64, execution_state=execution_state,
        review_state="none", billing_state="available", revision=1,
        budget=4000, created_at=NOW,
    )
    db.add(job)
    await db.flush()
    unit_id = str(uuid4())
    db.add(IntelligenceUnit(
        id=unit_id, job_id=job_id, user_id=OWNER, position=0,
        stage="extract", authorized_revision=1, target_refs=[],
        context_refs=[], context_hash="c" * 64, coverage_key="k" * 64,
        reserve_estimate=100, status=unit_status, fence="", created_at=NOW,
    ))
    attempt_id = None
    if attempt is not None:
        billing_state, dispatch_state = attempt
        attempt_id = str(uuid4())
        db.add(IntelligenceAttempt(
            id=attempt_id, job_id=job_id, unit_id=unit_id, attempt_no=1,
            user_id=OWNER, lease_id=None, fence="f" * 64,
            payload_hash="p" * 64, target_fingerprint="r" * 64,
            reserved_tokens=100, reserved_upper_bound=100,
            actual_in=None, actual_out=None,
            billing_state=billing_state, dispatch_state=dispatch_state,
            error_code=None, started_at=NOW, finished_at=None,
        ))
    await db.flush()
    return job_id, attempt_id


async def test_f6_verifies_traceable_receipts_and_quarantines_the_rest(
    session_factory,
):
    digest = personal_model._digest
    async with session_factory.begin() as db:
        forged_pid = await _plan(db, auth={"advice": {
            "statement": "采纳为可编辑计划草稿",
            "manifest_fingerprint": "a" * 64,
            "generation_receipt": {
                "task_id": "missing-task", "manifest_fingerprint": "a" * 64,
                "verified": True, "source": "server_task",
            },
        }})
        legacy_pid = await _plan(db, auth={"advice": {
            "statement": "采纳为可编辑计划草稿", "manifest_fingerprint": "b" * 64,
        }})
        run = _run(
            db,
            payload={"manifest_fingerprint": "c" * 64},
            result={
                "manifest_fingerprint": "c" * 64,
                "evidence_refs": [{
                    "kind": "goal", "source_id": "g1", "source_version": "1",
                }],
                "suggestion_revision": 3,
            },
        )
        await db.flush()
        run_id = run.id
        run_pid = await _plan(db, auth={"advice": {
            "statement": "采纳为可编辑计划草稿",
            "manifest_fingerprint": "c" * 64,
            "generation_receipt": {"run_id": run_id, "manifest_fingerprint": "c" * 64},
        }})
        trace_pid = await _plan(db, auth={"advice": {
            "statement": "模型方案采纳为可编辑草稿",
        }})
        trace_task = await _task(
            db, status="applied", fingerprint="d" * 64,
            operation="plan_options",
            authorization={"applied_plan": trace_pid},
        )
        current_pid = await _plan(db, auth={"advice": {
            "statement": "采纳为可编辑计划草稿",
            "generation_source": "local_deterministic",
            "generation_receipt": None,
            "receipt_contract": migration.F6_STEP,
        }})

        saved_refs = [{"kind": "goal", "source_id": "g-saved", "source_version": "2"}]
        saved_auth = {
            "result_digest": digest({
                "evidence_refs": saved_refs, "suggestion_revision": 5, "text": "建议",
            }),
            "saved_result": {
                "evidence_refs": saved_refs, "suggestion_revision": 5, "text": "建议",
            },
        }
        verified_task = await _task(db, authorization=saved_auth, status="completed")
        bad_task = await _task(
            db, status="applied",
            authorization={
                "result_digest": "wrong",
                "saved_result": {"evidence_refs": saved_refs, "text": "被改过"},
            },
        )
        new_task = await _task(
            db, status="ready",
            authorization={"receipt_contract": migration.F6_STEP},
        )

        trace_task_id = trace_task.id
        verified_task_id, bad_task_id = verified_task.id, bad_task.id
        new_task_id, task_fp = new_task.id, verified_task.fingerprint
        before = await migration.owner_migration_status(db, OWNER)
        assert before["status"] == migration.OWNER_PENDING
        assert before["report"]["advice_receipts"]["unclassified"] >= 4

        result = await migration.run_upgrade(db, OWNER, batch=50)
        stats = result["advice_receipts"]
        assert stats["plan_verified"] == 2
        assert stats["plan_legacy_unknown"] == 2
        assert stats["task_verified_receipt"] == 2
        assert stats["task_legacy_unknown"] == 1
        assert stats["task_current"] == 1
        assert result["owner_state"]["ready"] is True

        db.expire_all()
        forged = await db.get(PersonalPlan, forged_pid, populate_existing=True)
        forged_advice = forged.input_revision_set["advice"]
        assert forged_advice["generation_source"] == "legacy_unknown"
        assert forged_advice["generation_receipt"] is None
        assert forged_advice["receipt_migration"]["step"] == migration.F6_STEP

        legacy = await db.get(PersonalPlan, legacy_pid, populate_existing=True)
        assert legacy.input_revision_set["advice"]["generation_source"] == (
            "legacy_unknown"
        )

        run_plan = await db.get(PersonalPlan, run_pid, populate_existing=True)
        run_advice = run_plan.input_revision_set["advice"]
        assert run_advice["generation_source"] == "model_task"
        assert run_advice["generation_receipt"] == {
            "run_id": run_id, "task_id": None, "operation": "agent_turn",
            "manifest_fingerprint": "c" * 64, "suggestion_revision": 3,
            "verified": True, "source": "server_task",
        }

        traced = await db.get(PersonalPlan, trace_pid, populate_existing=True)
        trace_advice = traced.input_revision_set["advice"]
        assert trace_advice["generation_source"] == "model_task"
        assert trace_advice["manifest_fingerprint"] == "d" * 64
        assert trace_advice["generation_receipt"]["task_id"] == trace_task_id
        assert trace_advice["generation_receipt"]["verified"] is True

        current = await db.get(PersonalPlan, current_pid, populate_existing=True)
        assert current.input_revision_set["advice"]["generation_source"] == (
            "local_deterministic"
        )

        task = await db.get(
            PersonalDecisionModelTask, (OWNER, verified_task_id),
            populate_existing=True,
        )
        assert task.authorization["generation_receipt"]["verified"] is True
        assert task.authorization["generation_receipt"]["task_id"] == task.id
        assert task.authorization["generation_receipt"]["fingerprint"] == task_fp
        assert task.authorization["generation_receipt"]["evidence_refs"] == saved_refs

        bad = await db.get(
            PersonalDecisionModelTask, (OWNER, bad_task_id),
            populate_existing=True,
        )
        assert bad.authorization["generation_receipt"]["verified"] is False
        assert bad.authorization["generation_receipt"]["source"] == "legacy_unknown"

        fresh = await db.get(
            PersonalDecisionModelTask, (OWNER, new_task_id),
            populate_existing=True,
        )
        assert fresh.authorization["generation_receipt_migration"]["class"] == "current"

        summary = result["reconcile"]["advice_receipts"]
        assert summary["plan_unclassified"] == 0
        assert summary["tasks_unclassified"] == 0
        assert summary["plan_verified"] == 2
        assert summary["plan_local_deterministic"] == 1
        assert summary["plan_legacy_unknown"] == 2

        # Forged/untraceable task receipt is rejected by the live verifier.
        with pytest.raises(action_drafts.ActionAdoptionError):
            await action_drafts.verify_generation_receipt(
                db, OWNER,
                {"task_id": bad_task_id, "manifest_fingerprint": task_fp},
                manifest_fingerprint=task_fp, manifest_refs=saved_refs,
            )
        # Verified task receipt keeps working even after the old result body is
        # cleared, because the normalized verified receipt is self-contained.
        task.authorization = {
            key: value for key, value in task.authorization.items()
            if key != "saved_result"
        }
        await db.flush()
        accepted = await action_drafts.verify_generation_receipt(
            db, OWNER,
            {"task_id": verified_task_id, "manifest_fingerprint": task_fp},
            manifest_fingerprint=task_fp,
            manifest_refs=[saved_refs[0]],
        )
        assert accepted is not None and accepted["verified"] is True

        again = await migration.migrate_advice_receipts(db, OWNER)
        assert again["plans_already_classified"] == 5
        assert again["tasks_already_classified"] == 4
        assert again["plan_verified"] == 0
        assert again["task_verified_receipt"] == 0


async def test_f7_retires_unfrozen_authority_and_preserves_fee_history(
    session_factory,
):
    async with session_factory.begin() as db:
        queued_job, queued_attempt = await _legacy_job(
            db, execution_state="queued", unit_status="queued",
            attempt=("held", "queued"),
        )
        sent_job, sent_attempt = await _legacy_job(
            db, execution_state="running", unit_status="leased",
            attempt=("held", "sent"), marker="s",
        )
        terminal_job, settled_attempt = await _legacy_job(
            db, execution_state="completed", unit_status="completed",
            attempt=("settled", "sent"), marker="t",
        )
        legacy_run = _run(
            db, status="queued",
            payload={"personal_selection": {"claim_ids": ["c1"]}, "text": "问"},
        )
        valid_run = _run(
            db, status="queued",
            payload={
                "personal_selection": {"claim_ids": ["c1"]}, "text": "问",
                "personal_snapshot": "snap" * 8,
                "personal_history_confined": True,
            },
        )
        await db.flush()
        legacy_run_id, valid_run_id = legacy_run.id, valid_run.id

        before = await migration.owner_migration_status(db, OWNER)
        assert before["status"] == migration.OWNER_PENDING
        authority = before["report"]["legacy_authority"]
        assert authority["jobs_active_legacy"] == 2
        assert authority["agent_runs_active_legacy"] == 1
        assert authority["active_legacy"] == 3

        result = await migration.run_upgrade(db, OWNER, batch=50)
        stats = result["legacy_authority"]
        assert stats["jobs"] == 3
        assert stats["jobs_retired"] == 2
        assert stats["jobs_legacy_terminal"] == 1
        assert stats["units_retired"] == 2
        assert stats["attempts_cancelled"] == 1
        assert stats["attempts_unknown_preserved"] == 1
        assert stats["agent_runs_active"] == 2
        assert stats["agent_runs_retired"] == 1
        assert stats["agent_runs_current"] == 1
        assert result["owner_state"]["ready"] is True

        db.expire_all()
        retired = await db.get(IntelligenceJob, queued_job, populate_existing=True)
        assert retired.execution_state == "needs_reauthorize"
        assert retired.selection["contract_migration"]["step"] == migration.F7_STEP
        unit = await db.scalar(select(IntelligenceUnit).where(
            IntelligenceUnit.job_id == queued_job,
        ))
        assert unit.status == "needs_reauthorize"
        assert unit.lease_id is None and unit.lease_until is None
        attempt = await db.get(
            IntelligenceAttempt, queued_attempt, populate_existing=True,
        )
        assert attempt.billing_state == "cancelled"
        assert attempt.error_code == "legacy_contract_retired"

        sent = await db.get(IntelligenceJob, sent_job, populate_existing=True)
        assert sent.execution_state == "needs_reauthorize"
        sent_att = await db.get(
            IntelligenceAttempt, sent_attempt, populate_existing=True,
        )
        # Already-dispatched fee is preserved conservatively as unknown.
        assert sent_att.billing_state == "unknown"
        assert sent_att.dispatch_state == "unknown_result"

        terminal = await db.get(
            IntelligenceJob, terminal_job, populate_existing=True,
        )
        assert terminal.execution_state == "completed"
        assert terminal.selection["contract_migration"]["class"] == (
            "legacy_terminal_history"
        )
        settled = await db.get(
            IntelligenceAttempt, settled_attempt, populate_existing=True,
        )
        assert settled.billing_state == "settled"
        assert settled.dispatch_state == "sent"

        from sqlalchemy.orm import undefer

        legacy = await db.scalar(
            select(AgentRun).options(undefer(AgentRun.payload)).where(
                AgentRun.id == legacy_run_id
            )
        )
        assert legacy is not None and legacy.status == "failed"
        assert legacy.error_code == "legacy_contract_required"
        assert legacy.payload == {}
        valid = await db.scalar(
            select(AgentRun).options(undefer(AgentRun.payload)).where(
                AgentRun.id == valid_run_id
            )
        )
        assert valid is not None and valid.status == "queued"
        assert valid.payload["personal_snapshot"] == "snap" * 8

        after = await migration.reconcile(db, OWNER)
        assert after["legacy_authority"]["active_legacy"] == 0
        assert after["legacy_authority"]["agent_runs_active_legacy"] == 0

        second = await migration.migrate_legacy_authorities(db, OWNER)
        assert second["jobs_retired"] == 0
        assert second["agent_runs_retired"] == 0
        assert second["attempts_cancelled"] == 0
        assert second["attempts_unknown_preserved"] == 0
        assert second["jobs_legacy_terminal"] == 3


async def test_f7_dispatch_order_claim_guards_full_contract_and_legacy_selection(
    session_factory,
):
    now = datetime.now(UTC)
    async with session_factory.begin() as db:
        job = IntelligenceJob(
            id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
            fingerprint="a" * 64, authorization_fingerprint="a" * 64,
            level="L1", operation="extraction", mode="extraction",
            purpose="self", target_fingerprint="r" * 64,
            target_snapshot={"target_refs": [], "unit_digests": ["u" * 64]},
            policy="p", prompt_version="p1", schema_version="s1",
            pipeline_version="pipeline", manifest_hash="m" * 64,
            authorization_expiry=now + timedelta(minutes=5),
            execution_state="queued", review_state="none",
            billing_state="available", revision=1, budget=4000, created_at=now,
        )
        db.add(job)
        await db.flush()
        unit = IntelligenceUnit(
            id=str(uuid4()), job_id=job.id, user_id=OWNER, position=0,
            stage="extract", authorized_revision=1, target_refs=[],
            context_refs=[], context_hash="c" * 64, coverage_key="k" * 64,
            evidence_digest="e" * 64, outbound_digest="o" * 64,
            # Missing input/output ceilings: still an incomplete contract.
            reserve_upper_bound=100, status="queued", fence="", created_at=now,
        )
        db.add(unit)
        await db.flush()
        assert await worker._claim(db) is None
        await db.refresh(unit)
        await db.refresh(job)
        assert unit.status == "needs_reauthorize"
        assert job.execution_state == "needs_reauthorize"

        # Agent claim guard: even when owner state allows claiming, a legacy
        # personal-selection run is failed instead of replayed.
        await migration.record_owner_state(
            db, OWNER, status=migration.OWNER_READY, reason="test", report={},
        )
        session = AgentSession(
            id=str(uuid4()), user_id=OWNER, title="会话", workspace_id="default",
        )
        db.add(session)
        run = AgentRun(
            id=str(uuid4()), user_id=OWNER, actor_token_id="token",
            operation="agent_turn", executor_kind="agent", session_id=session.id,
            request_key=str(uuid4()), request_hash="r" * 64,
            payload={"personal_selection": {"claim_ids": ["c1"]}, "text": "问"},
            status="queued",
        )
        db.add(run)
        await db.flush()
        assert await worker._claim(db) is None
        from app.runtime.agent import store as agent_store

        claim = await agent_store.claim_agent_run(db, owner="scheduler", max_running=4)
        assert claim is None
        failed = await db.get(AgentRun, run.id, populate_existing=True)
        assert failed.status == "failed"
        assert failed.error_code == "legacy_contract_required"
