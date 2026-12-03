"""Second audit T22 regressions: plan deadlines, lineage and review statistics."""

from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.schemas.personal_planning import (
    PlanActionInput,
    PlanDraftUpdate,
    PlanInput,
    PlanRevisions,
)
from app.services import personal_planning as planning
from app.services import personal_profile as profile
from app.services import personal_reflection as reflection

WEEK = date(2026, 12, 7)


async def _capacity(session_factory, minutes=600):
    from app.schemas.personal_week import WeekCapacity
    from app.services import personal_week as weeks

    async with session_factory() as session:
        await weeks.set_capacity(session, "owner", WEEK, WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", goal="本周完成一个可交付成果",
            capacity_minutes=minutes,
        ))
        await session.commit()
        return (await weeks.read_week(session, "owner", WEEK)).revision


async def _goal(session_factory, target=None):
    from app.schemas.personal_planning import GoalInput

    async with session_factory() as session:
        goal = await planning.create_goal(session, "owner", GoalInput(
            request_key=uuid4(), title="周三前交稿", domain="personal", priority=1,
            success_criteria="提交成稿", target_date=target, status="active",
        ))
        await session.commit()
        return goal


async def _revisions(session, capacity_revision, goal):
    return PlanRevisions(
        capacity_revision=capacity_revision,
        ledger_revision=await planning.ledger_revision(session, "owner", WEEK),
        goal_revisions={goal.id: goal.revision},
    )


@pytest.mark.asyncio
async def test_action_cannot_finish_after_goal_deadline(session_factory):
    """S05/Q10: an action due Sunday cannot satisfy a Wednesday goal deadline."""
    capacity_revision = await _capacity(session_factory)
    goal = await _goal(session_factory, WEEK + timedelta(days=2))
    async with session_factory() as session:
        plan = await planning.save_draft(session, "owner", PlanInput(
            request_key=uuid4(), week_start=WEEK, goal_ids=[goal.id],
            revisions=await _revisions(session, capacity_revision, goal),
            actions=[PlanActionInput(
                title="完成排版", goal_ids=[goal.id], planned_minutes=120,
                due_date=WEEK + timedelta(days=6),
            )],
        ))
        await session.commit()
        assert plan.feasibility == "infeasible"
        assert any("截止日期" in item for item in plan.conflicts)


@pytest.mark.asyncio
async def test_dependency_order_is_a_hard_constraint(session_factory):
    """S05: dependencies must not run in reverse due-date order."""
    capacity_revision = await _capacity(session_factory)
    goal = await _goal(session_factory)
    async with session_factory() as session:
        first = PlanActionInput(
            id=uuid4(), title="先调研", goal_ids=[goal.id], planned_minutes=120,
            due_date=WEEK + timedelta(days=4),
        )
        second = PlanActionInput(
            id=uuid4(), title="后写作", goal_ids=[goal.id], planned_minutes=120,
            due_date=WEEK + timedelta(days=2), depends_on=[str(first.id)],
        )
        plan = await planning.save_draft(session, "owner", PlanInput(
            request_key=uuid4(), week_start=WEEK, goal_ids=[goal.id],
            revisions=await _revisions(session, capacity_revision, goal), actions=[first, second],
        ))
        await session.commit()
        assert plan.feasibility == "infeasible"
        assert any("依赖" in item for item in plan.conflicts)


@pytest.mark.asyncio
async def test_manual_update_keeps_actions_with_actual_investment(session_factory):
    """S06/Q11: ordinary edits cannot silently drop logged actions."""
    from app.models.personal_planning import PersonalPlan
    from app.schemas.personal_planning import PlanProgress
    capacity_revision = await _capacity(session_factory)
    goal = await _goal(session_factory)
    async with session_factory() as session:
        saved = await planning.save_draft(session, "owner", PlanInput(
            request_key=uuid4(), week_start=WEEK, goal_ids=[goal.id],
            revisions=await _revisions(session, capacity_revision, goal),
            actions=[PlanActionInput(
                title="已投入行动", goal_ids=[goal.id], planned_minutes=120,
            )],
        ))
        activated = await planning.activate(session, "owner", planning.PlanActivate(
            plan_id=saved.id, revision=saved.revision,
            revisions=await _revisions(session, capacity_revision, goal),
        ))
        action_id = activated.actions[0].id
        await planning.log_progress(session, "owner", PlanProgress(
            plan_id=activated.id, revision=activated.revision, request_key=uuid4(),
            action_id=action_id, occurred_on=WEEK, actual_minutes=30, completed=False,
            revisions=PlanRevisions(
                capacity_revision=capacity_revision,
                ledger_revision=activated.ledger_revision,
                goal_revisions={goal.id: goal.revision},
            ),
        ))
        current = await planning.read_plan(session, "owner", activated.id)
        paused = await planning.change_status(session, "owner", planning.PlanStatusInput(
            plan_id=current.id, revision=current.revision, status="paused",
            revisions=await _revisions(session, capacity_revision, goal),
        ))
        updated = await planning.update_draft(session, "owner", PlanDraftUpdate(
            plan_id=paused.id, revision=paused.revision, goal_ids=[goal.id], actions=[],
            revisions=await _revisions(session, capacity_revision, goal),
        ))
        await session.commit()
        assert [item.id for item in updated.actions] == [action_id]
        assert [item.title for item in updated.actions] == ["已投入行动"]
        assert {item.id for item in updated.actions} == {
            action["id"] for plan in await session.scalars(
                select(PersonalPlan).where(PersonalPlan.user_id == "owner")
            ) for action in plan.actions
        }


@pytest.mark.asyncio
async def test_review_does_not_count_never_activated_draft_actions(session_factory):
    """S12/Q14: ten unused drafts after one completed action do not lower completion rate."""
    capacity_revision = await _capacity(session_factory)
    goal = await _goal(session_factory)
    async with session_factory() as session:
        saved = await planning.save_draft(session, "owner", PlanInput(
            request_key=uuid4(), week_start=WEEK, goal_ids=[goal.id],
            revisions=await _revisions(session, capacity_revision, goal),
            actions=[PlanActionInput(title="真正完成", goal_ids=[goal.id], planned_minutes=60)],
        ))
        activated = await planning.activate(session, "owner", planning.PlanActivate(
            plan_id=saved.id, revision=saved.revision,
            revisions=await _revisions(session, capacity_revision, goal),
        ))
        await planning.log_progress(session, "owner", planning.PlanProgress(
            plan_id=activated.id, revision=activated.revision, request_key=uuid4(),
            action_id=activated.actions[0].id, occurred_on=WEEK,
            actual_minutes=60, completed=True,
            revisions=PlanRevisions(
                capacity_revision=capacity_revision,
                ledger_revision=activated.ledger_revision,
                goal_revisions={goal.id: goal.revision},
            ),
        ))
        for index in range(10):
            await planning.save_draft(session, "owner", PlanInput(
                request_key=uuid4(), week_start=WEEK, goal_ids=[goal.id],
                revisions=await _revisions(session, capacity_revision, goal),
                actions=[PlanActionInput(
                    title=f"未激活草稿 {index}", goal_ids=[goal.id], planned_minutes=60,
                )],
            ))
        await session.commit()
        snapshot = await reflection._snapshot(
            session, "owner", WEEK, WEEK + timedelta(days=6),
        )
        assert snapshot["summary"]["action_count"] == 1
        assert snapshot["summary"]["completed_action_count"] == 1
        assert "当前状态" in snapshot["summary"]["status_basis"]

        current_claims = await profile.list_claims(session, "owner")
        manual = await reflection.generate_artifact(session, "owner", type("Data", (), {
            "request_key": uuid4(), "artifact_type": "personal_manual",
            "title": "个人说明书", "review_id": None, "context_selection": None,
            "preview_hash": None, "privacy_scope": "personal",
        })())
        assert "历史事件" not in manual.content["markdown"] or not current_claims
