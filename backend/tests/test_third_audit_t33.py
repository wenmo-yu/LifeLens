"""Third audit T33: planning lifecycle business consistency (B310/B311)."""

from datetime import date, timedelta
from uuid import uuid4

import pytest

from app.schemas.personal_planning import GoalInput, PlanRevisions
from app.services import personal_planning as planning
from app.services import personal_source_review as source_review

WEEK = date(2026, 12, 7)


async def _setup(session, target=None, minutes=600):
    from app.schemas.personal_week import WeekCapacity
    from app.services import personal_week as weeks

    await weeks.set_capacity(session, "owner", WEEK, WeekCapacity(
        revision=0, time_zone="Asia/Shanghai", goal="完成交付",
        capacity_minutes=minutes,
    ))
    await session.flush()
    goal = await planning.create_goal(session, "owner", GoalInput(
        request_key=uuid4(), title="目标", domain="personal", priority=1,
        success_criteria="完成", target_date=target, status="active",
    ))
    await session.flush()
    week = await weeks.read_week(session, "owner", WEEK)
    revisions = PlanRevisions(
        capacity_revision=week.revision,
        ledger_revision=await planning.ledger_revision(session, "owner", WEEK),
        goal_revisions={goal.id: goal.revision},
    )
    return goal, revisions


@pytest.mark.asyncio
async def test_overdue_goal_without_action_due_is_not_feasible(session_factory):
    """Z17: a goal already past its deadline must not silently produce a plan."""
    async with session_factory.begin() as db:
        goal, revisions = await _setup(db, target=WEEK - timedelta(days=2))
        feasibility, conflicts, _ = await planning._validate(
            db, "owner", WEEK,
            [{"id": "a1", "title": "补救行动", "goal_ids": [goal.id],
              "planned_minutes": 60, "week_start": WEEK.isoformat(),
              "depends_on": [], "due_date": None, "origin": "manual"}],
            [goal.id], revisions, [],
        )
        assert feasibility != "feasible", "overdue goal must require re-confirmation or a remedy"


@pytest.mark.asyncio
async def test_within_week_deadline_requires_action_due(session_factory):
    """Z17: goal deadline inside the week but action has no due -> needs_input."""
    async with session_factory.begin() as db:
        goal, revisions = await _setup(db, target=WEEK + timedelta(days=2))
        feasibility, conflicts, _ = await planning._validate(
            db, "owner", WEEK,
            [{"id": "a1", "title": "行动", "goal_ids": [goal.id],
              "planned_minutes": 60, "week_start": WEEK.isoformat(),
              "depends_on": [], "due_date": None, "origin": "manual"}],
            [goal.id], revisions, [],
        )
        assert feasibility != "feasible"
        assert any("截止" in item or "期限" in item for item in conflicts)


@pytest.mark.asyncio
async def test_pending_goal_is_blocked_in_unified_validate(session_factory, monkeypatch):
    """Z18: a goal under source review must be blocked by the shared validator."""
    async with session_factory.begin() as db:
        goal, revisions = await _setup(db, target=WEEK + timedelta(days=4))
        monkeypatch.setattr(
            source_review, "pending_ids",
            _fake_pending({"goal": {goal.id}}),
        )
        feasibility, conflicts, _ = await planning._validate(
            db, "owner", WEEK,
            [{"id": "a1", "title": "行动", "goal_ids": [goal.id],
              "planned_minutes": 60, "week_start": WEEK.isoformat(),
              "depends_on": [], "due_date": WEEK.isoformat(), "origin": "manual"}],
            [goal.id], revisions, [],
        )
        assert feasibility != "feasible"
        assert any("复核" in item for item in conflicts)


def _fake_pending(pending):
    async def _pending(db, owner):
        return pending
    return _pending
