"""M3 §9.2/§9.3: authorized advice, explicit activation, independent adoption."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.runtime.agent import personal_tools
from app.schemas.agent import PersonalSourceSelection
from app.schemas.intelligence import (
    ActionDraftActivateIn,
    ActionDraftIn,
    IndependentGoalIn,
)
from app.schemas.personal_planning import GoalInput, PlanActionInput, PlanRevisions
from app.schemas.personal_week import WeekCapacity
from app.services import personal_dependency as dependency
from app.services import personal_planning as planning
from app.services import personal_week as weeks
from app.services.intelligence import action_drafts

pytestmark = pytest.mark.asyncio
OWNER = "m3-action-owner"
WEEK = date(2026, 12, 14)


async def _seed_claim(db):
    identifier = str(uuid4())
    now = datetime.now(UTC)
    db.add(PersonalClaim(
        id=identifier, user_id=OWNER, request_key=str(uuid4()),
        subject_key="custom.m3.action", kind="intention", privacy_scope="personal",
        allowed_purposes=["self", "planning"], revision=1, created_at=now,
    ))
    db.add(PersonalClaimVersion(
        claim_id=identifier, revision=1, user_id=OWNER,
        subject_key="custom.m3.action", value={"text": "工作日晚上学习一小时。"},
        valid_from=None, valid_to=None, date_precision="day", known_from=now,
        known_to=None, recorded_at=now,         approval_status="confirmed",
        source_refs=[f"record:{identifier}:1"], supersedes_id=None,
        context_excerpt="工作日晚上学习一小时。",
        provenance="manual_independent",
    ))
    await db.flush()
    return identifier


async def _revisions(db, capacity_revision, goal):
    return PlanRevisions(
        capacity_revision=capacity_revision,
        ledger_revision=await planning.ledger_revision(db, OWNER, WEEK),
        goal_revisions={goal.id: goal.revision},
    )


async def test_draft_requires_frozen_manifest_and_activation_checks_dependency(session_factory):
    async with session_factory() as db:
        await weeks.set_capacity(db, OWNER, WEEK, WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", goal="完成周计划",
            capacity_minutes=600,
        ))
        goal = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="完成学习计划", domain="personal",
            priority=1, status="active",
        ))
        claim_id = await _seed_claim(db)
        selection = {
            "purpose": "planning", "claim_ids": [claim_id],
            "claim_versions": {claim_id: 1}, "budget": 4000,
        }
        frozen = await personal_tools.preview_selection(db, OWNER, selection)
        payload = ActionDraftIn(
            request_key=uuid4(), selection=PersonalSourceSelection(**selection),
            manifest_fingerprint=frozen["fingerprint"], week_start=WEEK,
            goal_ids=[goal.id], revisions=await _revisions(db, 1, goal),
        )
        created = await action_drafts.create_draft(db, OWNER, payload)
        plan = created["plan"]
        assert plan["status"] == "draft"
        assert created["provenance"] == "dependent"
        assert created["evidence_refs"] == [
            {"kind": "claim", "source_id": claim_id, "source_version": "1"}
        ]

        activated = await action_drafts.activate(db, OWNER, ActionDraftActivateIn(
            plan_id=plan["id"], revision=plan["revision"],
            revisions=await _revisions(db, 1, goal),
        ))
        assert activated["plan"]["status"] == "active"

        second = await action_drafts.create_draft(db, OWNER, ActionDraftIn(
            request_key=uuid4(), selection=PersonalSourceSelection(**selection),
            manifest_fingerprint=frozen["fingerprint"], week_start=WEEK,
            goal_ids=[goal.id], revisions=await _revisions(db, 1, goal),
        ))
        stale = second["plan"]
        await dependency.invalidate(db, OWNER, "claim", claim_id, "test_source_removed")
        with pytest.raises(action_drafts.ActionAdoptionError, match="重新独立确认"):
            await action_drafts.require_current(db, OWNER, stale["id"], stale["revision"])
        visible = await planning.read_plan(db, OWNER, stale["id"])
        assert visible.review_state == "needs_review"
        with pytest.raises(planning.PlanConflict, match="认知依据已失效"):
            await planning.activate(db, OWNER, type("Data", (), {
                "plan_id": stale["id"], "revision": stale["revision"],
                "revisions": await _revisions(db, 1, goal), "replaces": [],
            })())


async def test_independent_adoption_creates_new_manual_provenance(session_factory):
    async with session_factory() as db:
        goal = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="仍想完成的学习目标", domain="personal",
            priority=1, status="active",
        ))
        result = await action_drafts.independently_adopt(db, OWNER, IndependentGoalIn(
            request_key=uuid4(), original_goal_id=goal.id,
            statement="即使原认知不再成立，我现在仍想完成学习目标。",
        ))
        assert result["provenance"] == "independently_adopted"
        assert result["original_goal_id"] == goal.id
        assert result["goal"]["id"] != goal.id
        assert result["goal"]["status"] == "active"
        assert result["claim"]["id"] != goal.id
        assert await dependency.active(
            db, OWNER, "goal", result["goal"]["id"], child_version=result["goal"]["revision"],
        )

        # A non-empty manifest without an exact edge is a fail-closed error.
        await dependency.assert_registered(db, OWNER, "goal", result["goal"]["id"], 1, [])
        with pytest.raises(ValueError, match="依赖边缺失"):
            await dependency.assert_registered(db, OWNER, "goal", "absent", 1, [{
                "kind": "claim", "source_id": "missing", "source_version": "1",
            }])


async def test_editing_adopted_draft_registers_dependencies_for_new_version(session_factory):
    """Plan edits must re-register exact dependency edges on the new version.

    Copying evidence_refs without edges bound to the new plan id/revision made
    an ordinary edit impossible to activate (assert_registered saw no edges).
    """
    from sqlalchemy import func, select

    from app.models.personal_dependency import PersonalDependency

    async with session_factory() as db:
        await weeks.set_capacity(db, OWNER, WEEK, WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", goal="完成周计划",
            capacity_minutes=600,
        ))
        goal = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="完成学习计划", domain="personal",
            priority=1, status="active",
        ))
        claim_id = await _seed_claim(db)
        selection = {
            "purpose": "planning", "claim_ids": [claim_id],
            "claim_versions": {claim_id: 1}, "budget": 4000,
        }
        frozen = await personal_tools.preview_selection(db, OWNER, selection)
        created = await action_drafts.create_draft(db, OWNER, ActionDraftIn(
            request_key=uuid4(), selection=PersonalSourceSelection(**selection),
            manifest_fingerprint=frozen["fingerprint"], week_start=WEEK,
            goal_ids=[goal.id], revisions=await _revisions(db, 1, goal),
        ))
        plan = created["plan"]
        edited = await planning.update_draft(db, OWNER, type("Data", (), {
            "plan_id": plan["id"], "revision": plan["revision"],
            "goal_ids": [goal.id], "revisions": await _revisions(db, 1, goal),
            "actions": [PlanActionInput(
                title="编辑后的行动", goal_ids=[goal.id], planned_minutes=30,
            )],
            "retired_action_ids": [],
        })())
        edges = await db.scalar(select(func.count()).where(
            PersonalDependency.owner_id == OWNER,
            PersonalDependency.child_kind == "plan",
            PersonalDependency.child_id == edited.id,
            PersonalDependency.child_version == edited.input_revision_set["evidence_version"],
            PersonalDependency.state == "active",
        ))
        assert edges == 1
        assert edited.input_revision_set.get("provenance") == "derived"
        assert edited.input_revision_set.get("advice")
        activated = await planning.activate(db, OWNER, type("Data", (), {
            "plan_id": edited.id, "revision": edited.revision,
            "revisions": await _revisions(db, 1, goal), "replaces": [],
        })())
        assert activated.status == "active"
