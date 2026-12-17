"""Round-19 R06/R10/R11: full erasure closure and exact revision scope."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.models.personal_finding import FindingCitation, PersonalFinding
from app.models.personal_interview import PersonalInterview
from app.models.personal_planning import PersonalPlan
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.schemas.personal_interview import InterviewInput
from app.schemas.personal_planning import (
    GoalInput,
    PlanActionInput,
    PlanInput,
    PlanRevisions,
)
from app.schemas.personal_profile import ClaimDraft
from app.services import personal_interview as interviews
from app.services import personal_planning as planning
from app.services import personal_profile as profile
from app.services import personal_text_provenance as provenance
from app.services import personal_week as weeks
from app.services.intelligence import findings as kernel
from app.services.intelligence import interview_policy
from app.services.intelligence import source_refs as refs
from app.services.intelligence.source_changes import SourceChange, propagate

pytestmark = pytest.mark.asyncio
OWNER = "round19-erasure-owner"
WEEK = date(2026, 12, 28)


async def _record(db, text: str) -> tuple[dict, str]:
    identifier = str(uuid4())
    db.add(PersonalRecord(
        id=identifier, user_id=OWNER, request_key=str(uuid4()),
        recorded_at=datetime.now(UTC), revision=1,
    ))
    db.add(PersonalRecordVersion(
        record_id=identifier, revision=1, body=text,
        event_date=WEEK, source_note="self_note",
    ))
    await db.flush()
    return {
        "kind": "record", "source_id": identifier, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support", "category": "self_report",
    }, identifier


async def test_source_erase_reaches_claim_derived_plan_field(session_factory):
    async with session_factory() as db:
        record_ref, record_id = await _record(db, "我准备换到新的岗位。")
        claim = await profile.create_claim(
            db, OWNER,
            ClaimDraft(
                subject_key="custom.round19.claim", kind="intention",
                value={"text": "准备换岗"}, privacy_scope="personal",
                allowed_purposes=["self", "planning"],
                source_refs=[f"record:{record_id}"],
            ),
            approved=True, request_key=str(uuid4()),
        )
        await weeks.set_capacity(db, OWNER, WEEK, None) if False else None
        await weeks.set_capacity(db, OWNER, WEEK, __import__(
            "app.schemas.personal_week", fromlist=["WeekCapacity"]
        ).WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", goal="本周计划", capacity_minutes=600,
        ))
        goal = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="换岗准备", domain="personal",
            priority=1, status="active",
        ))
        plan = await planning.save_draft(db, OWNER, PlanInput(
            request_key=uuid4(), week_start=WEEK, goal_ids=[goal.id],
            actions=[PlanActionInput(
                title="准备换岗材料", goal_ids=[goal.id], planned_minutes=60,
                week_start=WEEK, expected_outcome="完成材料",
            )],
            revisions=PlanRevisions(
                capacity_revision=1, ledger_revision=0,
                goal_revisions={goal.id: goal.revision},
            ),
        ))
        row = await db.get(PersonalPlan, plan.id, populate_existing=True)
        action_id = str(row.actions[0]["id"])
        await planning.set_generated_fields(db, OWNER, "plan", row.id, {
            f"actions.{action_id}.title": provenance.field_entry(
                [{"kind": "claim", "id": claim.id, "version": str(claim.version_revision)}],
                origin="model_derived",
            ),
        })
        await db.flush()

        summary = await propagate(db, SourceChange(
            owner=OWNER, kind="record", source_id=record_id, change_kind="erase",
            refs=(f"record:{record_id}:1",), reason="记录已撤回",
        ))
        assert summary["generated_text_redacted"]["fields_redacted"] >= 1
        refreshed = await db.get(PersonalPlan, row.id, populate_existing=True)
        assert refreshed.actions[0]["title"] == provenance.REDACTED_TEXT
        assert refreshed.actions[0]["planned_minutes"] == 60


async def test_historical_citation_deletion_does_not_demote_new_revision(session_factory):
    async with session_factory() as db:
        ref_a, record_a = await _record(db, "旧说法：我喜欢上午学习。")
        _, record_b = await _record(db, "新说法：我晚上学习更合适。")
        created = await kernel.create(
            db, OWNER, refs=[ref_a], statement="我喜欢上午学习。",
            category="self_report", modality="assertion",
            effect_key="round19-finding-v1",
        )
        finding_id = created["finding_id"]
        # Same evidence identity, different statement => a real v2 of the same
        # Finding. Rewrite only v2's citation to an independent current source,
        # reproducing the v1/A -> v2/B case from the audit.
        revised = await kernel.create(
            db, OWNER, refs=[ref_a], statement="我晚上学习更合适。",
            category="self_report", modality="assertion",
            effect_key="round19-finding-v2",
        )
        assert revised["finding_id"] == finding_id
        assert revised["revision"] == 2
        await db.execute(
            update(FindingCitation)
            .where(
                FindingCitation.finding_id == finding_id,
                FindingCitation.finding_revision == 2,
                FindingCitation.source_id == record_a,
            )
            .values(source_id=record_b)
        )
        finding = await db.get(PersonalFinding, finding_id, populate_existing=True)
        finding.status = "confirmed"
        await db.flush()

        await propagate(db, SourceChange(
            owner=OWNER, kind="record", source_id=record_a, change_kind="unlink",
            refs=(f"record:{record_a}:1",), reason="旧来源撤回",
        ))
        finding = await db.get(PersonalFinding, finding_id, populate_existing=True)
        assert finding.status == "confirmed"
        old_citation = await db.scalar(
            select(FindingCitation).where(
                FindingCitation.finding_id == finding_id,
                FindingCitation.finding_revision == 1,
                FindingCitation.source_id == record_a,
            )
        )
        assert old_citation.state == "invalidated"

        await propagate(db, SourceChange(
            owner=OWNER, kind="record", source_id=record_b, change_kind="unlink",
            refs=(f"record:{record_b}:1",), reason="当前来源撤回",
        ))
        finding = await db.get(PersonalFinding, finding_id, populate_existing=True)
        # The current v2 loses its only remaining support, so it is withdrawn;
        # deleting historical A alone left it confirmed above.
        assert finding.status == "withdrawn"


async def test_source_erase_clears_generated_question_but_keeps_user_text(session_factory):
    async with session_factory() as db:
        record_ref, record_id = await _record(db, "我最近在考虑转岗。")
        created = await kernel.create(
            db, OWNER, refs=[record_ref], statement="我最近在考虑转岗。",
            category="self_report", modality="assertion",
        )
        finding_id = created["finding_id"]
        generated_prompt = "你之前提到转岗，能否说明具体时间？"
        created_interview = await interviews.create_interview(db, OWNER, InterviewInput(
            request_key=uuid4(), topic="转岗",
            questions=[generated_prompt, "用户自己写的问题？"],
        ))
        row = await db.get(PersonalInterview, created_interview.id, populate_existing=True)
        questions = [dict(item) for item in row.questions]
        questions[0]["origin"] = "model"
        questions[0]["binding"] = {
            "provenance": "local_aggregation",
            "finding_revisions": [f"{finding_id}:1"],
            "evidence_refs": [f"record:{record_id}:1"],
        }
        row.questions = questions
        await db.flush()

        erased = await interview_policy.erase_generated_questions(
            db, OWNER, {"record": {record_id}, "finding": {finding_id}},
        )
        assert erased == 1
        refreshed = await db.get(PersonalInterview, row.id, populate_existing=True)
        by_prompt = [item for item in refreshed.questions]
        assert by_prompt[0]["prompt"] == ""
        assert by_prompt[0]["status"] == "superseded"
        assert by_prompt[0]["prompt_erased"] is True
        assert by_prompt[1]["prompt"] == "用户自己写的问题？"
