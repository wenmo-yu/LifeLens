"""Round-31: W29 review suggestion to confirmed plan and next-week handoff."""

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
)
from app.schemas.personal_reflection import ReviewInput
from app.schemas.personal_week import WeekCapacity
from app.services import personal_planning as planning
from app.services import personal_reflection as reflection
from app.services import personal_week as weeks
from app.services.intelligence import reflection_loop

pytestmark = pytest.mark.asyncio
OWNER = "round31-review-handoff"
WEEK1 = date(2026, 12, 14)
WEEK2 = date(2026, 12, 21)


async def _revisions(db, goal, capacity_revision: int, week: date) -> PlanRevisions:
    return PlanRevisions(
        capacity_revision=capacity_revision,
        ledger_revision=await planning.ledger_revision(db, OWNER, week),
        goal_revisions={goal.id: goal.revision},
    )


async def test_w29_review_suggestion_reaches_next_week_as_ledger_fact(session_factory):
    async with session_factory() as db:
        await weeks.set_capacity(db, OWNER, WEEK1, WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", goal="复盘第一周",
            capacity_minutes=600,
        ))
        second_capacity = await weeks.set_capacity(db, OWNER, WEEK2, WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", goal="复盘第二周",
            capacity_minutes=600,
        ))
        first_review = await reflection.create_review(db, OWNER, ReviewInput(
            request_key=uuid4(), period_type="week", period_start=WEEK1,
            findings="本周只验证了用户建议的边界。",
            next_adjustment="下周每天学习三十分钟", status="confirmed",
        ))
        goal = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="按复盘建议调整学习节奏", domain="personal",
            priority=1, status="active",
        ))
        draft = await planning.save_draft(db, OWNER, PlanInput(
            request_key=uuid4(), week_start=WEEK2, goal_ids=[goal.id],
            actions=[PlanActionInput(
                title="每天学习三十分钟", goal_ids=[goal.id], planned_minutes=30,
            )],
            revisions=await _revisions(db, goal, second_capacity.revision, WEEK2),
        ))
        activated = await planning.activate(db, OWNER, PlanActivate(
            plan_id=draft.id, revision=draft.revision,
            revisions=await _revisions(db, goal, second_capacity.revision, WEEK2),
        ))
        await planning.log_progress(db, OWNER, PlanProgress(
            plan_id=draft.id, revision=activated.revision,
            request_key=uuid4(), action_id=activated.actions[0].id,
            occurred_on=WEEK2, actual_minutes=30, outcome="按建议完成",
            revisions=await _revisions(db, goal, second_capacity.revision, WEEK2),
        ))
        second_review = await reflection.create_review(db, OWNER, ReviewInput(
            request_key=uuid4(), period_type="week", period_start=WEEK2,
            findings="下周已按建议执行。",
            next_adjustment="保持每天三十分钟", status="confirmed",
        ))

        summary = await reflection_loop.change_summary(
            db, OWNER, review_id=second_review.id,
        )
        assert summary["review_id"] == second_review.id
        assert any(
            item["week"] == WEEK2.isoformat() and item["actual_minutes"] == 30
            for item in summary["actual_logs"]
        )
        assert any(
            item["text"] == "保持每天三十分钟"
            and item["requires_confirmation"] is True
            for item in summary["user_suggested_adjustments"]
        )
        assert first_review.period_start == WEEK1
