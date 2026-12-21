"""Round-29: W27 route adjustment with an actual log, pause and resume."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from app.schemas.personal_planning import (
    GoalInput,
    PlanActionInput,
    PlanActivate,
    PlanInput,
    PlanProgress,
    PlanRevisions,
    PlanStatusInput,
)
from app.schemas.personal_week import WeekCapacity
from app.services import personal_planning as planning
from app.services import personal_week as weeks

pytestmark = pytest.mark.asyncio
OWNER = "round29-plan-lifecycle"
WEEK = date(2026, 12, 21)


async def _revisions(db, goal, capacity_revision: int = 1) -> PlanRevisions:
    return PlanRevisions(
        capacity_revision=capacity_revision,
        ledger_revision=await planning.ledger_revision(db, OWNER, WEEK),
        goal_revisions={goal.id: goal.revision},
    )


async def test_w27_route_change_with_actual_log_can_pause_and_resume(session_factory):
    async with session_factory() as db:
        saved = await weeks.set_capacity(db, OWNER, WEEK, WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", goal="路线调整验收",
            capacity_minutes=600,
        ))
        goal = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="完成路线调整", domain="personal",
            priority=1, status="active",
        ))
        created = await planning.save_draft(db, OWNER, PlanInput(
            request_key=uuid4(), week_start=WEEK, goal_ids=[goal.id],
            actions=[PlanActionInput(
                title="按路线完成学习", goal_ids=[goal.id], planned_minutes=120,
            )],
            revisions=await _revisions(db, goal, saved.revision),
        ))
        assert created.status == "draft"
        activated = await planning.activate(db, OWNER, PlanActivate(
            plan_id=created.id, revision=created.revision,
            revisions=await _revisions(db, goal, saved.revision),
        ))
        assert activated.status == "active"
        action_id = activated.actions[0].id

        logged = await planning.log_progress(db, OWNER, PlanProgress(
            plan_id=created.id, revision=activated.revision,
            request_key=uuid4(), action_id=action_id,
            occurred_on=WEEK, actual_minutes=45, outcome="已按调整路线投入",
            revisions=await _revisions(db, goal, saved.revision),
        ))
        assert logged.revision > activated.revision

        paused = await planning.change_status(db, OWNER, PlanStatusInput(
            plan_id=created.id, revision=logged.revision, status="paused",
            revisions=await _revisions(db, goal, saved.revision),
        ))
        assert paused.status == "paused"

        resumed = await planning.change_status(db, OWNER, PlanStatusInput(
            plan_id=created.id, revision=paused.revision, status="active",
            revisions=await _revisions(db, goal, saved.revision),
        ))
        assert resumed.status == "active"
        assert any(
            getattr(action, "actual_minutes", None) == 45 for action in resumed.actions
        )
