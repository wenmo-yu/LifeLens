"""Third-round review regressions: lifecycle, authority and operation contracts."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_dependency import PersonalDependency
from app.models.personal_finding import (
    FindingCitation,
    PersonalFinding,
    PersonalFindingVersion,
)
from app.models.personal_planning import PersonalPlan
from app.services import personal_dependency as dependency
from app.services import personal_planning as planning
from app.services import personal_record as records
from app.services.intelligence import findings as kernel
from app.services.intelligence import source_changes

pytestmark = pytest.mark.asyncio
OWNER = "round3-contract-owner"


async def _finding_from_record(db, text: str, record_id: str):
    ref = {
        "kind": "record", "source_id": record_id, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": kernel.source_refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support", "category": "self_report",
        "modality": "assertion",
    }
    made = await kernel.create(
        db, OWNER, refs=[ref], statement=text, category="self_report",
        modality="assertion", quality_state="validated",
    )
    return await db.get(PersonalFinding, made["finding_id"], populate_existing=True)


async def test_erase_purges_body_with_only_erased_support(session_factory):
    """Privacy erase clears statement text; ordinary correction keeps history."""
    async with session_factory.begin() as db:
        record = await records.create_record(
            db, OWNER, str(uuid4()), records.RecordInput(body="敏感原文陈述"),
        )
        finding = await _finding_from_record(db, "敏感原文陈述", str(record.id))
        await db.flush()
        assert "敏感原文陈述" in (
            await db.get(
                PersonalFindingVersion, (finding.id, finding.current_revision)
            )
        ).statement

        await source_changes.propagate(db, source_changes.SourceChange(
            owner=OWNER, kind="record", source_id=str(record.id),
            change_kind="erase", refs=(f"record:{record.id}:1",),
        ))
        await db.flush()
        version = await db.get(
            PersonalFindingVersion, (finding.id, finding.current_revision)
        )
        assert version.statement == kernel.ERASED_STATEMENT
        # Citation metadata survives for audit without raw text.
        cites = (await db.scalars(select(FindingCitation).where(
            FindingCitation.finding_id == finding.id,
        ))).all()
        assert cites


async def test_correct_keeps_finding_body_as_history(session_factory):
    async with session_factory.begin() as db:
        record = await records.create_record(
            db, OWNER, str(uuid4()), records.RecordInput(body="合法历史陈述"),
        )
        finding = await _finding_from_record(db, "合法历史陈述", str(record.id))
        await db.flush()
        await source_changes.propagate(db, source_changes.SourceChange(
            owner=OWNER, kind="record", source_id=str(record.id),
            change_kind="correct", old_version="1", new_version="2",
            refs=(f"record:{record.id}:1",),
        ))
        await db.flush()
        version = await db.get(
            PersonalFindingVersion, (finding.id, finding.current_revision)
        )
        assert version.statement == "合法历史陈述"


async def test_invalidated_evidence_is_not_reactivated_by_edit(session_factory):
    """Editing a derived plan must not launder invalidated evidence into a new edge."""
    from datetime import date

    from app.schemas.personal_planning import GoalInput, PlanActionInput, PlanRevisions
    from app.schemas.personal_week import WeekCapacity
    from app.services import personal_week as weeks

    week = date(2026, 12, 21)
    async with session_factory.begin() as db:
        await weeks.set_capacity(db, OWNER, week, WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", goal="计划", capacity_minutes=600,
        ))
        goal = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="目标", domain="personal",
            priority=1, status="active",
        ))
        revisions = PlanRevisions(
            capacity_revision=1, ledger_revision=await planning.ledger_revision(db, OWNER, week),
            goal_revisions={goal.id: goal.revision},
        )
        draft = await planning.save_draft(db, OWNER, __import__(
            "app.schemas.personal_planning", fromlist=["PlanInput"]
        ).PlanInput(
            request_key=uuid4(), week_start=week, goal_ids=[goal.id],
            actions=[PlanActionInput(title="行动", goal_ids=[goal.id], planned_minutes=30)],
            revisions=revisions,
        ))
        stored = await db.get(PersonalPlan, draft.id, populate_existing=True)
        stored.input_revision_set = {
            **revisions.model_dump(),
            "provenance": "derived",
            "evidence_refs": [{"kind": "record", "source_id": str(uuid4()), "source_version": "1"}],
        }
        ref = stored.input_revision_set["evidence_refs"][0]
        await dependency.register(
            db, OWNER, ref["kind"], ref["source_id"], ref["source_version"],
            "plan", stored.id, stored.revision, "analysis_input",
        )
        invalidated = await dependency.invalidate(
            db, OWNER, ref["kind"], ref["source_id"], "test_invalidation",
            parent_version=ref["source_version"],
        )
        assert invalidated == 1, f"expected one invalidated edge, got {invalidated}"
        assert not await planning.inputs_current(db, stored)
        await db.flush()
        edited = await planning.update_draft(db, OWNER, __import__(
            "app.schemas.personal_planning", fromlist=["PlanDraftUpdate"]
        ).PlanDraftUpdate(
            plan_id=stored.id, revision=stored.revision, goal_ids=[goal.id],
            actions=[PlanActionInput(title="新行动", goal_ids=[goal.id], planned_minutes=30)],
            revisions=revisions, retired_action_ids=[],
        ))
        assert edited.review_state == "needs_review"
        edges = (await db.scalars(select(PersonalDependency).where(
            PersonalDependency.owner_id == OWNER,
            PersonalDependency.child_kind == "plan",
            PersonalDependency.child_id == edited.id,
            PersonalDependency.child_version == str(edited.revision),
        ))).all()
        assert not edges


async def test_l3_reauthorize_dispatches_to_synthesis_operation(session_factory, monkeypatch):
    """Different operations own their re-authorisation; L3 must not use L0-L2 preview."""
    from app.models.intelligence_job import IntelligenceJob
    from app.services.intelligence import analysis

    called = {}

    async def fake_reauthorize(db, owner, job, **kwargs):
        called["operation"] = job.operation
        called["kwargs"] = kwargs
        return {"id": job.id, "revision": job.revision + 1}

    from app.services.intelligence import synthesis
    monkeypatch.setattr(synthesis, "reauthorize_job", fake_reauthorize)

    async with session_factory.begin() as db:
        from datetime import UTC, datetime

        now = datetime.now(UTC)
        job = IntelligenceJob(
            id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
            level="L3", operation="synthesis", mode="synthesis", purpose="self",
            execution_state="expired", revision=1, budget=4000,
            fingerprint="a" * 64, authorization_fingerprint="a" * 64,
            target_fingerprint="b" * 64,
            target_snapshot={"target_refs": [], "payload_digest": "c" * 64},
            selection={"topic_id": str(uuid4()), "mode": "synthesis"},
            manifest_hash="d" * 64, policy="synthesis-1",
            prompt_version="1", schema_version="1", pipeline_version="synthesis-1",
            deletion_epoch=0, created_at=now,
        )
        db.add(job)
        await db.flush()
        result = await analysis.reauthorize_job(
            db, OWNER, job.id, request_key=str(uuid4()), fingerprint="a" * 64,
            refs=[], level="L3", purpose="self", budget=4000, target=None, mode="synthesis",
        )
        assert result["revision"] == 2
        assert called["operation"] == "synthesis"
        assert called["kwargs"]["budget"] == 4000
