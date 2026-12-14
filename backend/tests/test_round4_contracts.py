"""Round-4 review regressions: version semantics, erasure and receipt truth."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_dependency import PersonalDependency
from app.models.personal_finding import PersonalFindingVersion
from app.models.personal_planning import PersonalPlan
from app.services import personal_dependency as dependency
from app.services import personal_planning as planning
from app.services.intelligence import action_drafts
from app.services.intelligence import findings as kernel

pytestmark = pytest.mark.asyncio
OWNER = "round4-contract-owner"


async def test_progress_logging_keeps_evidence_valid(session_factory):
    """Logging real time advances entity revision but must not drop the grant."""
    from app.schemas.personal_planning import GoalInput, PlanActionInput, PlanRevisions
    from app.schemas.personal_week import WeekCapacity
    from app.services import personal_week as weeks

    week = __import__("datetime").date(2026, 12, 28)
    async with session_factory.begin() as db:
        await weeks.set_capacity(db, OWNER, week, WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", goal="目标", capacity_minutes=600,
        ))
        goal = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="目标", domain="personal",
            priority=1, status="active",
        ))
        rev = PlanRevisions(
            capacity_revision=1, ledger_revision=await planning.ledger_revision(db, OWNER, week),
            goal_revisions={goal.id: goal.revision},
        )
        from app.schemas.personal_planning import PlanInput
        draft = await planning.save_draft(db, OWNER, PlanInput(
            request_key=uuid4(), week_start=week, goal_ids=[goal.id],
            actions=[PlanActionInput(title="行动", goal_ids=[goal.id], planned_minutes=30)],
            revisions=rev,
        ))
        stored = await db.get(PersonalPlan, draft.id, populate_existing=True)
        stored.input_revision_set = {
            **rev.model_dump(), "provenance": "derived", "evidence_version": "1",
            "evidence_refs": [{"kind": "record", "source_id": str(uuid4()), "source_version": "1"}],
        }
        ref = stored.input_revision_set["evidence_refs"][0]
        await dependency.register(
            db, OWNER, ref["kind"], ref["source_id"], ref["source_version"],
            "plan", stored.id, "1", "analysis_input",
        )
        assert await planning.inputs_current(db, stored)
        # Simulate a progress write's entity-revision bump (as log_progress does).
        stored.revision += 1
        await db.flush()
        # Same row, new entity revision: evidence_version still "1", edge intact.
        assert await planning.inputs_current(db, stored)
        edges = (await db.scalars(select(PersonalDependency).where(
            PersonalDependency.child_id == stored.id,
            PersonalDependency.child_kind == "plan",
        ))).all()
        assert edges and all(e.state == "active" for e in edges)


async def test_erasure_purges_confirmed_finding_body_per_version(session_factory):
    """A confirmed (claimed) derived Finding is still erased; per version."""
    from app.services import personal_record as records
    from app.services.intelligence import source_changes

    async with session_factory.begin() as db:
        record = await records.create_record(
            db, OWNER, str(uuid4()), records.RecordInput(body="私人原文"),
        )
        rid = str(record.id)
        text = "私人原文"
        ref = {
            "kind": "record", "source_id": rid, "source_version": "1",
            "span_start": 0, "span_end": len(text),
            "span_hash": kernel.source_refs.span_hash(text, 0, len(text)),
            "subject": "self", "role": "support", "category": "self_report",
            "modality": "assertion",
        }
        made = await kernel.create(
            db, OWNER, refs=[ref], statement=text,
            category="self_report", modality="assertion", quality_state="validated",
        )
        finding = await db.get(
            __import__("app.models.personal_finding", fromlist=["PersonalFinding"]).PersonalFinding,
            made["finding_id"], populate_existing=True,
        )
        # Simulate a user confirmation (Claim link) - must NOT protect the body.
        finding.claim_id = str(uuid4())
        await db.flush()
        await source_changes.propagate(db, source_changes.SourceChange(
            owner=OWNER, kind="record", source_id=rid,
            change_kind="erase", refs=(f"record:{rid}:1",),
        ))
        await db.flush()
        version = await db.get(
            PersonalFindingVersion, (finding.id, finding.current_revision)
        )
        assert version.statement == kernel.ERASED_STATEMENT


async def test_forged_generation_receipt_is_rejected(session_factory):
    """A client-declared receipt without a real server task is not trusted."""
    with pytest.raises(action_drafts.ActionAdoptionError):
        async with session_factory.begin() as db:
            await action_drafts.verify_generation_receipt(
                db, OWNER, {"run_id": str(uuid4()), "manifest_fingerprint": "f" * 64},
                manifest_fingerprint="f" * 64, manifest_refs=[],
            )


async def test_unit_digests_are_bound_into_authorization_fingerprint():
    """Segmented (L1/L2) grants bind each Unit's outbound digest, like L3."""
    from app.services.intelligence import fingerprints as fp

    base = dict(
        owner=OWNER, target_refs=[], purpose="self", budget=4000, level="L2",
        token_id=None, recipient="r" * 64, pipeline_version="p",
        prompt_version="1", schema_version="1", deletion_epoch=0, mode="incremental",
    )
    with_one = fp.authorization_fingerprint(**base, unit_digests=["a" * 64])
    with_two = fp.authorization_fingerprint(**base, unit_digests=["a" * 64, "b" * 64])
    without = fp.authorization_fingerprint(**base)
    assert len({with_one, with_two, without}) == 3
