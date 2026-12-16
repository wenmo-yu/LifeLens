"""Round-15 regressions: K12 field-level source mapping for Goal/Plan/Decision.

Generated text copied from a source is erased by exact field provenance while
independently authored text and the business skeleton stay intact.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.models.personal_dependency import PersonalDependency
from app.models.personal_planning import (
    PersonalDecision,
    PersonalGoal,
    PersonalGoalVersion,
    PersonalPlan,
)
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.schemas.agent import PersonalSourceSelection
from app.schemas.intelligence import ActionDraftIn
from app.schemas.personal_model import ExtractEdit, ExtractedItem
from app.schemas.personal_planning import (
    GoalInput,
    GoalUpdate,
    PlanActionInput,
    PlanDraftUpdate,
    PlanInput,
    PlanRevisions,
)
from app.schemas.personal_week import WeekCapacity
from app.security.auth import Principal
from app.services import personal_calendar as calendar
from app.services import personal_dependency as dependency
from app.services import personal_model_adoption as adoption
from app.services import personal_planning as planning
from app.services import personal_profile as profile
from app.services import personal_text_provenance as provenance
from app.services import personal_week as weeks
from app.services.intelligence import action_drafts
from app.services.intelligence.source_changes import SourceChange, propagate

pytestmark = pytest.mark.asyncio
OWNER = "round15-k12-owner"
WEEK = date(2026, 12, 14)


async def _revisions(db, owner: str, goal: PersonalGoal) -> PlanRevisions:
    return PlanRevisions(
        capacity_revision=(await weeks.read_week(db, owner, WEEK)).revision,
        ledger_revision=await planning.ledger_revision(db, owner, WEEK),
        goal_revisions={goal.id: goal.revision},
    )


async def _seed_claim(db, owner: str, text: str = "工作日晚上学习一小时。") -> str:
    identifier = str(uuid4())
    now = datetime.now(UTC)
    db.add(PersonalClaim(
        id=identifier, user_id=owner, request_key=str(uuid4()),
        subject_key="custom.round15.claim", kind="intention",
        privacy_scope="personal", allowed_purposes=["self", "planning"],
        revision=1, created_at=now,
    ))
    db.add(PersonalClaimVersion(
        claim_id=identifier, revision=1, user_id=owner,
        subject_key="custom.round15.claim", value={"text": text},
        valid_from=None, valid_to=None, date_precision="day", known_from=now,
        known_to=None, recorded_at=now, approval_status="confirmed",
        source_refs=[f"record:{identifier}:1"], supersedes_id=None,
        context_excerpt=text, provenance="manual_independent",
    ))
    await db.flush()
    return identifier


async def _seed_workspace(db, owner: str):
    await calendar.require_start(db, owner, WEEK)
    await weeks.set_capacity(db, owner, WEEK, WeekCapacity(
        revision=0, time_zone="Asia/Shanghai", goal="完成个人计划",
        capacity_minutes=600,
    ))
    goal = await planning.create_goal(db, owner, GoalInput(
        request_key=uuid4(), title="独立目标", domain="personal",
        priority=1, status="active",
    ))
    return goal


async def test_candidate_goal_and_decision_fields_redacted_on_source_erase(session_factory):
    async with session_factory() as db:
        record_id = str(uuid4())
        actor = Principal(user_id=OWNER, token_id=None, scopes=("*",))
        goal_receipt = await adoption.apply_candidate(
            db, actor, f"record:{record_id}",
            ExtractedItem(
                source_id=uuid4(), quote="我想在下个月完成转岗准备。",
                text="下个月完成转岗准备", kind="goal",
            ),
            ExtractEdit(index=0, text="下个月完成转岗准备", event_date=date(2026, 12, 31)),
        )
        decision_receipt = await adoption.apply_candidate(
            db, actor, f"record:{record_id}",
            ExtractedItem(
                source_id=uuid4(), quote="我在考虑是否接受新的岗位。",
                text="是否接受新岗位", kind="decision",
            ),
            ExtractEdit(index=1, text="是否接受新岗位", decision_options=["接受", "暂缓"]),
        )
        goal = await db.get(PersonalGoal, goal_receipt["id"])
        decision = await db.get(PersonalDecision, decision_receipt["id"])
        assert goal is not None and decision is not None
        assert goal.field_provenance["contract"] == provenance.CONTRACT
        title_sources = goal.field_provenance["fields"]["title"]["sources"]
        assert {"kind": "record", "id": record_id} in title_sources
        assert decision.field_provenance["fields"]["question"]["sources"] == title_sources
        version = await db.scalar(select(PersonalGoalVersion).where(
            PersonalGoalVersion.goal_id == goal.id,
            PersonalGoalVersion.revision == goal.revision,
        ))
        assert version.snapshot["field_provenance"]["fields"]["title"]["origin"] == "model_derived"

        # An unrelated source erasure must not touch these generated fields.
        untouched = await planning.erase_generated_text(
            db, OWNER, {"record": [str(uuid4())]},
        )
        assert untouched["fields_redacted"] == 0
        assert goal.title == "下个月完成转岗准备"
        assert decision.question == "是否接受新岗位"

        summary = await propagate(db, SourceChange(
            owner=OWNER, kind="record", source_id=record_id, change_kind="erase",
            refs=(f"record:{record_id}:1",), reason="记录已隐私撤回",
        ))
        assert summary["generated_text_redacted"]["fields_redacted"] >= 2
        assert goal.title == provenance.REDACTED_TEXT
        assert goal.domain == "personal" and goal.priority == 1
        assert decision.question == provenance.REDACTED_TEXT
        assert decision.options == ["接受", "暂缓"]
        assert goal.field_provenance["fields"] == {}
        assert decision.field_provenance["fields"] == {}
        assert goal.field_provenance["redacted"][0]["reason"] == "source_erased"
        snapshot = (await db.scalar(select(PersonalGoalVersion).where(
            PersonalGoalVersion.goal_id == goal.id,
            PersonalGoalVersion.revision == goal.revision,
        ))).snapshot
        assert snapshot["title"] == provenance.REDACTED_TEXT
        assert snapshot["field_provenance"]["fields"] == {}

        # Idempotent: the same provenance is never redacted twice.
        again = await planning.erase_generated_text(db, OWNER, {"record": [record_id]})
        assert again["fields_redacted"] == 0


async def test_plan_field_provenance_tracks_user_edits_and_claim_delete(session_factory):
    async with session_factory() as db:
        goal = await _seed_workspace(db, OWNER)
        claim_id = await _seed_claim(db, OWNER)
        revisions = await _revisions(db, OWNER, goal)
        created = await planning.save_draft(db, OWNER, PlanInput(
            request_key=uuid4(), week_start=WEEK, goal_ids=[goal.id],
            actions=[
                PlanActionInput(
                    title="模型行动A", goal_ids=[goal.id], planned_minutes=60,
                    week_start=WEEK, expected_outcome="模型产出A",
                ),
                PlanActionInput(
                    title="模型行动B", goal_ids=[goal.id], planned_minutes=120,
                    week_start=WEEK, expected_outcome="模型产出B",
                ),
            ],
            revisions=revisions,
        ))
        plan = await db.get(PersonalPlan, created.id, populate_existing=True)
        action_a, action_b = [str(item["id"]) for item in plan.actions]
        claim_source = provenance.field_entry(
            [{"kind": "claim", "id": claim_id, "version": "1"}],
            origin="model_derived",
        )
        await planning.set_generated_fields(db, OWNER, "plan", plan.id, {
            f"actions.{action_a}.title": claim_source,
            f"actions.{action_a}.expected_outcome": claim_source,
            f"actions.{action_b}.title": claim_source,
            f"actions.{action_b}.expected_outcome": claim_source,
        })
        await dependency.register(
            db, OWNER, "claim", claim_id, "1", "plan", plan.id,
            planning.evidence_version(plan), "analysis_input",
        )

        # The user rewrites only action A's title; that field becomes manual.
        edited = await planning.update_draft(db, OWNER, PlanDraftUpdate(
            plan_id=plan.id, revision=plan.revision, goal_ids=[goal.id],
            actions=[
                PlanActionInput(
                    id=UUID(action_a), title="我自己改写的行动A", goal_ids=[goal.id],
                    planned_minutes=60, week_start=WEEK, expected_outcome="模型产出A",
                ),
                PlanActionInput(
                    id=UUID(action_b), title="模型行动B", goal_ids=[goal.id],
                    planned_minutes=120, week_start=WEEK, expected_outcome="模型产出B",
                ),
            ],
            revisions=revisions,
        ))
        edited_row = await db.get(PersonalPlan, edited.id, populate_existing=True)
        fields = edited_row.field_provenance["fields"]
        assert f"actions.{action_a}.title" not in fields
        assert f"actions.{action_a}.expected_outcome" in fields
        assert f"actions.{action_b}.title" in fields
        assert f"actions.{action_b}.expected_outcome" in fields

        await profile.forget_claim(db, OWNER, claim_id, 1)
        await db.flush()
        # Superseded v1 loses every generated copy (history included).
        first = await db.get(PersonalPlan, plan.id, populate_existing=True)
        assert all(
            item["title"] == provenance.REDACTED_TEXT
            and item["expected_outcome"] == provenance.REDACTED_TEXT
            for item in first.actions
        )
        # Current v2 keeps the user-authored title and all skeleton numbers.
        refreshed = await db.get(PersonalPlan, edited.id, populate_existing=True)
        by_id = {item["id"]: item for item in refreshed.actions}
        assert by_id[action_a]["title"] == "我自己改写的行动A"
        assert by_id[action_a]["expected_outcome"] == provenance.REDACTED_TEXT
        assert by_id[action_a]["planned_minutes"] == 60
        assert by_id[action_b]["title"] == provenance.REDACTED_TEXT
        assert by_id[action_b]["expected_outcome"] == provenance.REDACTED_TEXT
        assert by_id[action_b]["planned_minutes"] == 120
        assert refreshed.feasibility == "needs_input"
        assert refreshed.field_provenance["fields"] == {}

        edges = list(await db.scalars(select(PersonalDependency).where(
            PersonalDependency.owner_id == OWNER,
            PersonalDependency.parent_kind == "claim",
            PersonalDependency.parent_id == claim_id,
        )))
        assert edges and all(edge.state == "invalidated" for edge in edges)


async def test_goal_history_redacted_but_user_rewrites_stay(session_factory):
    async with session_factory() as db:
        record_id, other_record = str(uuid4()), str(uuid4())
        actor = Principal(user_id=OWNER, token_id=None, scopes=("*",))
        receipt = await adoption.apply_candidate(
            db, actor, f"record:{record_id}",
            ExtractedItem(
                source_id=uuid4(), quote="未来半年准备出国交换。",
                text="未来半年准备出国交换", kind="goal",
            ),
            ExtractEdit(index=0, text="未来半年准备出国交换"),
        )
        goal = await db.get(PersonalGoal, receipt["id"], populate_existing=True)
        # Non-text structural edit keeps provenance for the unchanged title.
        await planning.update_goal(db, OWNER, goal.id, GoalUpdate(
            revision=goal.revision, priority=3, domain="development",
        ))
        goal = await db.get(PersonalGoal, goal.id, populate_existing=True)
        versions = list(await db.scalars(
            select(PersonalGoalVersion)
            .where(PersonalGoalVersion.goal_id == goal.id)
            .order_by(PersonalGoalVersion.revision)
        ))
        assert len(versions) == 2
        assert all(
            row.snapshot["title"] == "未来半年准备出国交换"
            and row.snapshot["field_provenance"]["fields"]["title"]
            for row in versions
        )

        # A second goal where the user replaced the generated title: the old
        # generated version is still erased, the user rewrite is untouched.
        rewritten_receipt = await adoption.apply_candidate(
            db, actor, f"record:{record_id}",
            ExtractedItem(
                source_id=uuid4(), quote="想在年底前读完三本书。",
                text="想在年底前读完三本书", kind="goal",
            ),
            ExtractEdit(index=1, text="想在年底前读完三本书"),
        )
        rewritten = await db.get(PersonalGoal, rewritten_receipt["id"], populate_existing=True)
        await planning.update_goal(db, OWNER, rewritten.id, GoalUpdate(
            revision=rewritten.revision, title="我自己写的阅读目标",
        ))
        rewritten = await db.get(PersonalGoal, rewritten.id, populate_existing=True)
        assert rewritten.field_provenance["fields"] == {}

        unrelated = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="完全独立的目标", domain="personal",
            priority=2, status="draft",
        ))
        await planning.erase_generated_text(db, OWNER, {"record": [other_record]})
        assert goal.title == "未来半年准备出国交换"

        await planning.erase_generated_text(db, OWNER, {"record": [record_id]})
        goal = await db.get(PersonalGoal, goal.id, populate_existing=True)
        assert goal.title == provenance.REDACTED_TEXT
        assert goal.domain == "development" and goal.priority == 3
        versions = list(await db.scalars(
            select(PersonalGoalVersion)
            .where(PersonalGoalVersion.goal_id == goal.id)
            .order_by(PersonalGoalVersion.revision)
        ))
        assert all(row.snapshot["title"] == provenance.REDACTED_TEXT for row in versions)
        assert all(row.snapshot["domain"] for row in versions)
        rewritten = await db.get(PersonalGoal, rewritten.id, populate_existing=True)
        assert rewritten.title == "我自己写的阅读目标"
        rewritten_versions = list(await db.scalars(
            select(PersonalGoalVersion)
            .where(PersonalGoalVersion.goal_id == rewritten.id)
            .order_by(PersonalGoalVersion.revision)
        ))
        assert rewritten_versions[0].snapshot["title"] == provenance.REDACTED_TEXT
        assert rewritten_versions[-1].snapshot["title"] == "我自己写的阅读目标"
        unrelated_row = await db.get(PersonalGoal, unrelated.id)
        assert unrelated_row.title == "完全独立的目标"
        assert unrelated_row.field_provenance is None


async def test_action_draft_manifest_fields_redacted_on_claim_erase(session_factory):
    async with session_factory() as db:
        goal = await _seed_workspace(db, OWNER)
        claim_id = await _seed_claim(db, OWNER)
        selection = {
            "purpose": "planning", "claim_ids": [claim_id],
            "claim_versions": {claim_id: 1}, "budget": 4000,
        }
        from app.runtime.agent import personal_tools

        frozen = await personal_tools.preview_selection(db, OWNER, selection)
        created = await action_drafts.create_draft(db, OWNER, ActionDraftIn(
            request_key=uuid4(), selection=PersonalSourceSelection(**selection),
            manifest_fingerprint=frozen["fingerprint"], week_start=WEEK,
            goal_ids=[goal.id], revisions=await _revisions(db, OWNER, goal),
            actions=[PlanActionInput(
                title="模型建议行动", goal_ids=[goal.id], planned_minutes=60,
                expected_outcome="模型建议产出",
            )],
        ))
        plan_row = await db.get(PersonalPlan, created["plan"]["id"], populate_existing=True)
        action_id = str(plan_row.actions[0]["id"])
        fields = plan_row.field_provenance["fields"]
        assert fields[f"actions.{action_id}.title"]["sources"][0]["kind"] == "claim"
        assert fields[f"actions.{action_id}.expected_outcome"]["sources"][0]["id"] == claim_id

        await profile.forget_claim(db, OWNER, claim_id, 1)
        await db.flush()
        refreshed = await db.get(PersonalPlan, plan_row.id, populate_existing=True)
        assert refreshed.actions[0]["title"] == provenance.REDACTED_TEXT
        assert refreshed.actions[0]["expected_outcome"] == provenance.REDACTED_TEXT
        assert refreshed.actions[0]["planned_minutes"] == 60
        assert (
            refreshed.input_revision_set["advice"]["manifest_fingerprint"]
            == frozen["fingerprint"]
        )
        assert refreshed.field_provenance["fields"] == {}
