"""Q16/Q24: effective weekly boundaries, restart and historical goal state."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.models.personal_planning import PersonalGoal
from app.schemas.personal_planning import GoalInput, GoalUpdate, PlanInput, PlanRevisions
from app.schemas.personal_reflection import ReviewInput, ReviewScheduleInput
from app.schemas.personal_week import CalendarInput, WeekActual, WeekCapacity, WeekPlan
from app.services import personal_calendar as calendar
from app.services import personal_planning as planning
from app.services import personal_reflection as reflection
from app.services import personal_week as weeks


async def test_q16_frozen_windows_short_transition_and_local_scheduler(
    session_factory, monkeypatch,
):
    owner = "calendar-owner"
    frozen = date(2026, 11, 30)
    bridge = date(2026, 12, 7)
    effective = date(2026, 12, 9)
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 11, 30, 14, tzinfo=UTC))
    async with session_factory.begin() as db:
        await weeks.set_capacity(db, owner, frozen, WeekCapacity(
            revision=0, capacity_minutes=120, goal="已安排的周", time_zone="Asia/Shanghai",
        ))
        plan = await weeks.save_plan(db, owner, frozen, WeekPlan(
            revision=1, actions=[{"title": "旧窗口行动", "planned_minutes": 20}],
        ))
        log = await weeks.log_action(db, owner, frozen, WeekActual(
            revision=plan.revision, request_key=uuid4(), action_id=plan.actions[0].id,
            occurred_on=frozen, actual_minutes=13,
        ))
        requested = CalendarInput(first_weekday=2, time_zone="America/Los_Angeles")
        settings = await calendar.save(db, owner, requested)
        assert settings.pending_from == effective
        assert settings.window.week_end == bridge
        assert settings.first_weekday == 0
        assert (await calendar.save(db, owner, requested)).pending_from == effective
        assert len(await calendar.export_rules(db, owner)) == 1
        await reflection.save_review_schedule(db, owner, ReviewScheduleInput(
            period_type="week", period_start=frozen, status="active",
        ))
    async with session_factory.begin() as db:
        before = datetime(2026, 12, 9, 7, 59, tzinfo=UTC)
        ran = await reflection.trigger_due_reviews(db, now=before)
        assert [item.period_start for item in ran] == [bridge]
        assert (await weeks.read_week(db, owner, frozen)).logs == log.logs
        assert (await calendar.settings(db, "other-owner", effective)).window.week_start == bridge
    async with session_factory.begin() as db:
        boundary = datetime(2026, 12, 9, 8, tzinfo=UTC)
        ran = await reflection.trigger_due_reviews(db, now=boundary)
        assert [item.period_start for item in ran] == [effective]
        reviews = await reflection.list_reviews(db, owner)
        assert [(item.period_start, item.period_end) for item in reviews] == [
            (bridge, date(2026, 12, 8)), (frozen, date(2026, 12, 6)),
        ]
        assert reviews[-1].summary["known_actual_minutes"] == 13
        with pytest.raises(calendar.InvalidWeek):
            await weeks.read_week(db, owner, date(2026, 12, 14))
        new_plan = await planning.save_draft(db, owner, PlanInput(
            request_key=uuid4(), week_start=effective,
            revisions=PlanRevisions(capacity_revision=0, ledger_revision=0),
        ))
        assert new_plan.week_end == date(2026, 12, 16)
        assert new_plan.time_zone == "America/Los_Angeles"
    async with session_factory.begin() as db:
        assert await reflection.trigger_due_reviews(db, now=boundary) == []
        await weeks.purge_weeks(db, owner)
        assert await calendar.export_rules(db, owner) == []


async def test_q24_review_uses_known_goal_revision_and_removes_private_history(
    session_factory, monkeypatch,
):
    owner = "history-owner"
    initial = datetime(2025, 5, 1, tzinfo=UTC)
    revised = datetime(2025, 12, 31, 16, tzinfo=UTC)  # 1 Jan in the review's zone.
    monkeypatch.setattr(planning, "_now", lambda: initial)
    async with session_factory.begin() as db:
        goal = await planning.create_goal(db, owner, GoalInput(
            request_key=uuid4(), title="当年目标", domain="personal", priority=1, status="active",
        ))
        db.add(PersonalGoal(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()), title="旧资料当前标题",
            domain="personal", priority=1, status="completed", revision=4, created_at=initial,
        ))
    monkeypatch.setattr(planning, "_now", lambda: revised)
    async with session_factory.begin() as db:
        current = await planning.update_goal(db, owner, goal.id, GoalUpdate(
            revision=goal.revision, status="completed", title="次年修改",
        ))
        review = await reflection.create_review(db, owner, ReviewInput(
            request_key=uuid4(), period_type="year", period_start=date(2025, 1, 1),
            findings="按周期结束时的目标版本回看",
        ))
        saved = review.input_snapshot["goals"]
        assert [(item["title"], item["status"], item["revision"]) for item in saved] == [
            ("当年目标", "active", 1),
        ]
        assert review.summary["goal_state_unknown_count"] == 1
        assert current.status == "completed"
        assert "次年修改" not in str(review.input_snapshot)
        assert "旧资料当前标题" not in str(review.input_snapshot)
        history = (await planning.export_planning_data(db, owner))[0]["personal_goal_versions"]
        assert len(history) == 2
        await planning.forget_goal(db, owner, goal.id, current.revision)
        history = (await planning.export_planning_data(db, owner))[0]["personal_goal_versions"]
        assert history == []
        with pytest.raises(LookupError):
            await reflection.read_review(db, owner, review.id)
