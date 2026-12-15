"""Round-8 regressions: K01/F5 legacy Plan authority classification migration.

Legacy plans may have no ``evidence_version`` or have edges registered against
older entity revisions (2/3). The migration must bind a stable version only
from a unique, consistent evidence set, keep old edge states, never create a
new active grant and quarantine ambiguous/advice-only authorities.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_dependency import PersonalDependency
from app.models.personal_planning import PersonalDecisionModelTask, PersonalPlan
from app.services import personal_planning as planning
from app.services.intelligence import migration

pytestmark = pytest.mark.asyncio
OWNER = "round8-plan-authority-owner"
NOW = datetime.now(UTC)
WEEK = date(2026, 12, 14)


async def _plan(
    db, *, auth: dict | None = None, revision: int = 1, status: str = "draft",
) -> str:
    identifier = str(uuid4())
    db.add(PersonalPlan(
        id=identifier, user_id=OWNER, request_key=str(uuid4()),
        logical_key=identifier, week_start=WEEK, revision=revision, status=status,
        goal_ids=[], actions=[{
            "id": str(uuid4()), "title": "行动", "goal_ids": [],
            "planned_minutes": 30, "week_start": WEEK.isoformat(),
            "depends_on": [], "due_date": None, "origin": "manual",
        }],
        input_revision_set=auth or {
            "capacity_revision": 1, "ledger_revision": 0, "goal_revisions": {},
        },
        feasibility="feasible", created_at=NOW, was_activated=False,
    ))
    await db.flush()
    return identifier


def _edge(
    plan_id: str, version: str, *, kind: str, source_id: str,
    source_version: str = "1", state: str = "active",
) -> PersonalDependency:
    return PersonalDependency(
        id=str(uuid4()), owner_id=OWNER, parent_kind=kind, parent_id=source_id,
        parent_version=source_version, child_kind="plan", child_id=plan_id,
        child_version=version, edge_kind="analysis_input", provenance="derived",
        role="support", state=state, created_at=NOW,
        invalidated_at=NOW if state == "invalidated" else None, reason=None,
    )


async def _read(db, plan_id: str) -> PersonalPlan:
    db.expire_all()
    plan = await db.get(PersonalPlan, plan_id, populate_existing=True)
    assert plan is not None
    return plan


async def test_legacy_revision_edges_adopt_stable_version_once(session_factory):
    async with session_factory.begin() as db:
        pid = await _plan(db)
        db.add_all([
            _edge(pid, "2", kind="goal", source_id="goal-a", source_version="4"),
            _edge(pid, "2", kind="ledger", source_id=WEEK.isoformat(),
                  source_version="7"),
        ])
        await db.flush()

        stats = await planning.migrate_plan_authority(db, OWNER)
        assert stats["plans"] == 1
        assert stats["migrated_current"] == 1
        plan = await _read(db, pid)
        auth = plan.input_revision_set
        assert auth["evidence_version"] == "2"
        assert auth["provenance"] == "derived"
        assert "authority_status" not in auth
        assert auth["authority_migration"]["step"] == planning.K01_MIGRATION_STEP
        assert planning.evidence_version(plan) == "2"
        assert {
            (ref["kind"], ref["source_id"], ref["source_version"])
            for ref in auth["evidence_refs"]
        } == {("goal", "goal-a", "4"), ("ledger", WEEK.isoformat(), "7")}
        assert await planning.inputs_current(db, plan) is True
        # Old edges are preserved untouched (no new active grant fabricated).
        edges = list(await db.scalars(select(PersonalDependency).where(
            PersonalDependency.child_id == pid,
        )))
        assert len(edges) == 2 and all(row.state == "active" for row in edges)

        # Idempotent: second run does not reclassify or change the row.
        snapshot = dict(auth)
        again = await planning.migrate_plan_authority(db, OWNER)
        assert again["already_classified"] == 1
        assert again["migrated_current"] == 0
        plan = await _read(db, pid)
        assert plan.input_revision_set == snapshot


async def test_ambiguous_versions_fail_closed_even_with_version_one_edges(
    session_factory,
):
    async with session_factory.begin() as db:
        pid = await _plan(db)
        # Version "1" matches the old fallback, but two distinct active sets
        # exist: the migration must never pick one by max/fallback.
        db.add_all([
            _edge(pid, "1", kind="goal", source_id="goal-old"),
            _edge(pid, "2", kind="goal", source_id="goal-new"),
        ])
        await db.flush()
        stats = await planning.migrate_plan_authority(db, OWNER)
        assert stats["needs_review_ambiguous"] == 1
        plan = await _read(db, pid)
        auth = plan.input_revision_set
        assert auth["authority_status"] == "needs_review"
        assert "evidence_version" not in auth
        assert auth["provenance"] == "derived"
        assert await planning.inputs_current(db, plan) is False
        summary = await planning.plan_authority_summary(db, OWNER)
        assert summary == {
            "total": 1, "stable": 0, "manual_independent": 0,
            "needs_review": 1, "legacy_unclassified": 0,
        }
        # Migration created no edges.
        count = len(list(await db.scalars(select(PersonalDependency).where(
            PersonalDependency.child_id == pid,
        ))))
        assert count == 2


async def test_frozen_refs_without_edges_are_quarantined(session_factory):
    async with session_factory.begin() as db:
        pid = await _plan(db, auth={
            "capacity_revision": 1, "ledger_revision": 0, "goal_revisions": {},
            "evidence_refs": [
                {"kind": "goal", "source_id": "goal-x", "source_version": "3"},
            ],
        })
        stats = await planning.migrate_plan_authority(db, OWNER)
        assert stats["needs_review_missing_edges"] == 1
        plan = await _read(db, pid)
        auth = plan.input_revision_set
        assert auth["authority_status"] == "needs_review"
        assert auth["provenance"] == "derived"
        assert "evidence_version" not in auth
        assert auth["evidence_refs"][0]["source_id"] == "goal-x"
        assert await planning.inputs_current(db, plan) is False


async def test_invalidated_edges_keep_history_and_stay_isolated(session_factory):
    async with session_factory.begin() as db:
        pid = await _plan(db)
        db.add(_edge(
            pid, "3", kind="goal", source_id="goal-dead",
            source_version="2", state="invalidated",
        ))
        await db.flush()
        stats = await planning.migrate_plan_authority(db, OWNER)
        assert stats["migrated_invalidated"] == 1
        plan = await _read(db, pid)
        auth = plan.input_revision_set
        assert auth["evidence_version"] == "3"
        assert auth["provenance"] == "derived"
        assert auth["authority_status"] == "needs_review"
        assert await planning.inputs_current(db, plan) is False
        edges = list(await db.scalars(select(PersonalDependency).where(
            PersonalDependency.child_id == pid,
        )))
        assert len(edges) == 1
        assert edges[0].state == "invalidated"


async def test_manual_plan_is_explicit_and_model_trace_is_not(session_factory):
    async with session_factory.begin() as db:
        manual_pid = await _plan(db)
        traced_pid = await _plan(db)
        advised_pid = await _plan(db, auth={
            "capacity_revision": 1, "ledger_revision": 0, "goal_revisions": {},
            "advice": {"statement": "模型方案采纳为可编辑草稿"},
        })
        db.add(PersonalDecisionModelTask(
            user_id=OWNER, id=str(uuid4()), actor_token_id=str(uuid4()),
            decision_id=str(uuid4()), decision_revision=1, fingerprint="f" * 64,
            authorization={"applied_plan": traced_pid}, status="applied",
            expires_at=NOW, created_at=NOW, operation="plan_options", usage=None,
            selection={"week": WEEK.isoformat()},
        ))
        await db.flush()
        stats = await planning.migrate_plan_authority(db, OWNER)
        assert stats["migrated_manual_independent"] == 1
        assert stats["needs_review_advice_only"] == 2

        manual = await _read(db, manual_pid)
        auth = manual.input_revision_set
        assert auth["provenance"] == "manual_independent"
        assert auth["evidence_version"] == "1"
        assert "authority_status" not in auth
        assert await planning.inputs_current(db, manual) is True

        for pid in (traced_pid, advised_pid):
            row = await _read(db, pid)
            state = row.input_revision_set
            assert state["provenance"] == "derived"
            assert state["authority_status"] == "needs_review"
            assert "evidence_version" not in state
            assert await planning.inputs_current(db, row) is False


async def test_explicit_versions_are_validated_without_rebuilding_edges(
    session_factory,
):
    async with session_factory.begin() as db:
        good_pid = await _plan(db, auth={
            "capacity_revision": 1, "ledger_revision": 0, "goal_revisions": {},
            "evidence_version": "4", "provenance": "derived",
            "evidence_refs": [
                {"kind": "goal", "source_id": "goal-ok", "source_version": "5"},
            ],
        })
        bad_pid = await _plan(db, auth={
            "capacity_revision": 1, "ledger_revision": 0, "goal_revisions": {},
            "evidence_version": "5", "provenance": "derived",
            "evidence_refs": [
                {"kind": "goal", "source_id": "goal-missing", "source_version": "5"},
            ],
        })
        explicit_manual_pid = await _plan(db, auth={
            "capacity_revision": 1, "ledger_revision": 0, "goal_revisions": {},
            "evidence_version": "1", "provenance": "manual_independent",
            "evidence_refs": [],
        })
        db.add(_edge(
            good_pid, "4", kind="goal", source_id="goal-ok", source_version="5",
        ))
        await db.flush()
        stats = await planning.migrate_plan_authority(db, OWNER)
        assert stats["validated_current"] == 1
        assert stats["validated_inconsistent"] == 1
        assert stats["validated_manual"] == 1

        good = await _read(db, good_pid)
        assert "authority_status" not in good.input_revision_set
        assert await planning.inputs_current(db, good) is True

        bad = await _read(db, bad_pid)
        assert bad.input_revision_set["evidence_version"] == "5"
        assert bad.input_revision_set["authority_status"] == "needs_review"
        assert await planning.inputs_current(db, bad) is False

        manual = await _read(db, explicit_manual_pid)
        assert "authority_status" not in manual.input_revision_set
        assert await planning.inputs_current(db, manual) is True


async def test_run_upgrade_flows_plan_classification_and_reconcile(
    session_factory,
):
    async with session_factory.begin() as db:
        pid = await _plan(db)
        db.add(_edge(pid, "2", kind="goal", source_id="goal-up", source_version="1"))
        await db.flush()
        result = await migration.run_upgrade(db, OWNER, batch=50)
        assert result["migration"]["insights"] == 0
        assert result["plan_authority"]["migrated_current"] == 1
        assert result["reconcile"]["balanced"] is True
        assert result["reconcile"]["plan_authority"] == {
            "total": 1, "stable": 1, "manual_independent": 0,
            "needs_review": 0, "legacy_unclassified": 0,
        }
        assert result["legacy_runs_retired"] == 0

        second = await migration.run_upgrade(db, OWNER, batch=50)
        assert second["plan_authority"]["already_classified"] == 1
        assert second["plan_authority"]["migrated_current"] == 0
        assert second["reconcile"] == result["reconcile"]


async def test_new_manual_draft_declares_authority_and_echo_is_ignored(
    session_factory,
):
    from app.schemas.personal_planning import (
        PlanActionInput,
        PlanInput,
        PlanRevisions,
    )

    async with session_factory.begin() as db:
        saved = await planning.save_draft(db, OWNER, PlanInput(
            request_key=uuid4(), week_start=WEEK, goal_ids=[],
            actions=[PlanActionInput(title="写周报", planned_minutes=30)],
            revisions=PlanRevisions(capacity_revision=0, ledger_revision=0),
        ))
        stored = await db.get(PersonalPlan, saved.id, populate_existing=True)
        assert stored is not None
        auth = stored.input_revision_set
        assert auth["provenance"] == "manual_independent"
        assert auth["evidence_version"] == "1"
        assert auth["evidence_refs"] == []
        assert await planning.inputs_current(db, stored) is True
        summary = await planning.plan_authority_summary(db, OWNER)
        assert summary["manual_independent"] == 1
        assert summary["legacy_unclassified"] == 0
        # A client echoing the whole input_revision_set back only re-submits
        # the three business keys; authority metadata is ignored, not trusted.
        echoed = PlanRevisions.model_validate({
            **auth, "capacity_revision": 0, "ledger_revision": 0,
        })
        assert echoed.model_dump() == {
            "capacity_revision": 0, "ledger_revision": 0, "goal_revisions": {},
        }

