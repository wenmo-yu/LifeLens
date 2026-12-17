"""Round-18 R03/R04: immutable cognition vs mutable ledger, one use gate."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from app.models.learning import LearningProgress
from app.models.personal_planning import PersonalPlan
from app.schemas.personal_planning import (
    CareerActivation,
    GoalInput,
    PlanActionInput,
    PlanActivate,
    PlanInput,
    PlanRevisions,
    PlanStatusInput,
)
from app.schemas.personal_week import WeekCapacity
from app.services import personal_dependency as dependency
from app.services import personal_planning as planning
from app.services import personal_week as weeks

pytestmark = pytest.mark.asyncio
OWNER = "round18-plan-owner"
WEEK = date(2026, 12, 21)


async def _workspace(db, *, capacity: int = 600):
    await weeks.set_capacity(db, OWNER, WEEK, WeekCapacity(
        revision=0, time_zone="Asia/Shanghai", goal="本周计划",
        capacity_minutes=capacity,
    ))
    return await planning.create_goal(db, OWNER, GoalInput(
        request_key=uuid4(), title="认知目标", domain="personal",
        priority=1, status="active",
    ))


def _revisions(goal, *, ledger: int, capacity: int = 1) -> PlanRevisions:
    return PlanRevisions(
        capacity_revision=capacity, ledger_revision=ledger,
        goal_revisions={goal.id: goal.revision},
    )


async def _derived_draft(db, goal, *, authority_status: str | None = None):
    result = await planning.save_draft(db, OWNER, PlanInput(
        request_key=uuid4(), week_start=WEEK, goal_ids=[goal.id],
        actions=[PlanActionInput(
            title="依据目标行动", goal_ids=[goal.id], planned_minutes=120,
            week_start=WEEK,
        )],
        revisions=_revisions(goal, ledger=0),
    ))
    row = await db.get(PersonalPlan, result.id, populate_existing=True)
    authority = dict(row.input_revision_set or {})
    authority.update({
        "provenance": "derived",
        "evidence_version": "1",
        "evidence_refs": [
            {"kind": "goal", "source_id": goal.id, "source_version": str(goal.revision)},
            {"kind": "capacity", "source_id": WEEK.isoformat(), "source_version": "1"},
            {"kind": "ledger", "source_id": WEEK.isoformat(), "source_version": "0"},
        ],
    })
    if authority_status:
        authority["authority_status"] = authority_status
    row.input_revision_set = authority
    await dependency.register(
        db, OWNER, "goal", goal.id, goal.revision,
        "plan", row.id, "1", "analysis_input",
    )
    await db.flush()
    return row


async def test_model_plan_activation_log_pause_resume_survives_ledger_bumps(session_factory):
    async with session_factory() as db:
        goal = await _workspace(db)
        row = await _derived_draft(db, goal)
        active = await planning.activate(db, OWNER, PlanActivate(
            plan_id=row.id, revision=row.revision, replaces=[],
            revisions=_revisions(goal, ledger=0),
        ))
        assert active.status == "active"

        paused = await planning.change_status(db, OWNER, PlanStatusInput(
            plan_id=row.id, revision=active.revision, status="paused",
            revisions=_revisions(goal, ledger=1),
        ))
        assert paused.status == "paused"
        resumed = await planning.change_status(db, OWNER, PlanStatusInput(
            plan_id=row.id, revision=paused.revision, status="active",
            revisions=_revisions(goal, ledger=2),
        ))
        assert resumed.status == "active"
        # Cognition edge is still the authority; scheduling revisions were
        # legitimately advanced by activation and pause.
        authority = resumed.input_revision_set
        assert any(ref["kind"] == "goal" for ref in authority["evidence_refs"])
        assert any(ref["kind"] == "ledger" for ref in authority["evidence_refs"])


async def test_quarantined_authority_blocks_activation_and_resume(session_factory):
    async with session_factory() as db:
        goal = await _workspace(db)
        row = await _derived_draft(db, goal, authority_status="needs_review")
        with pytest.raises(planning.PlanConflict, match="尚未核实"):
            await planning.activate(db, OWNER, PlanActivate(
                plan_id=row.id, revision=row.revision, replaces=[],
                revisions=_revisions(goal, ledger=0),
            ))


async def test_invalid_cognition_edge_blocks_resume_but_not_pause(session_factory):
    async with session_factory() as db:
        goal = await _workspace(db)
        row = await _derived_draft(db, goal)
        active = await planning.activate(db, OWNER, PlanActivate(
            plan_id=row.id, revision=row.revision, replaces=[],
            revisions=_revisions(goal, ledger=0),
        ))
        await dependency.invalidate(db, OWNER, "goal", goal.id, "测试认知撤回")
        paused = await planning.change_status(db, OWNER, PlanStatusInput(
            plan_id=row.id, revision=active.revision, status="paused",
            revisions=_revisions(goal, ledger=1),
        ))
        assert paused.status == "paused"
        with pytest.raises(planning.PlanConflict, match="认知依据已失效"):
            await planning.change_status(db, OWNER, PlanStatusInput(
                plan_id=row.id, revision=paused.revision, status="active",
                revisions=_revisions(goal, ledger=2),
            ))


async def test_career_activation_declares_authority_on_new_plan(session_factory):
    async with session_factory() as db:
        goal = await _workspace(db)
        learning = LearningProgress(
            id=str(uuid4()), user_id=OWNER, plan_id="career-plan",
            skill="数据分析", stage=1, status="待开始",
        )
        db.add(learning)
        await db.flush()
        result = await planning.activate_career_learning(db, OWNER, CareerActivation(
            request_key=uuid4(), learning_id=learning.id, goal_id=goal.id,
            title="完成数据分析练习", planned_minutes=90, week_start=WEEK,
            revisions=_revisions(goal, ledger=0),
        ))
        row = await db.get(PersonalPlan, result.id, populate_existing=True)
        assert row.status == "active"
        assert row.input_revision_set["provenance"] == "manual_independent"
        assert row.input_revision_set["evidence_refs"] == []
