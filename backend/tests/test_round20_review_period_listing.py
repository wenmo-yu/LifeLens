"""Round-20 R13/R14: review period isolation and honest synthesis listing."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from app.models.personal_finding import PersonalFinding, PersonalFindingVersion
from app.models.personal_planning import PersonalPlan, PersonalPlanLog
from app.models.personal_reflection import PersonalReview
from app.schemas.personal_reflection import ReviewInput
from app.services import personal_reflection as reflection
from app.services.intelligence import reflection_loop, synthesis

pytestmark = pytest.mark.asyncio
OWNER = "round20-review-owner"
WEEK_A = date(2026, 12, 14)
WEEK_B = date(2026, 12, 21)


async def _plan(db, week: date) -> PersonalPlan:
    plan = PersonalPlan(
        id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
        logical_key=str(uuid4()), week_start=week, revision=1, status="completed",
        goal_ids=[], actions=[], input_revision_set={}, feasibility="feasible",
        created_at=datetime.now(UTC), was_activated=True,
    )
    db.add(plan)
    await db.flush()
    return plan


async def _review(db, period_start: date) -> PersonalReview:
    created = await reflection.create_review(db, OWNER, ReviewInput(
        request_key=uuid4(), period_type="week", period_start=period_start,
        findings="观察", status="confirmed",
    ))
    return await db.get(PersonalReview, created.id, populate_existing=True)


async def test_change_summary_with_review_id_only_uses_that_period(session_factory):
    async with session_factory() as db:
        plan_a, plan_b = await _plan(db, WEEK_A), await _plan(db, WEEK_B)
        review_a = await _review(db, WEEK_A)
        await _review(db, WEEK_B)
        now = datetime.now(UTC)
        for plan, when, minutes in ((plan_a, WEEK_A, 30), (plan_b, WEEK_B, 90)):
            db.add(PersonalPlanLog(
                id=str(uuid4()), user_id=OWNER, plan_id=plan.id, action_id=str(uuid4()),
                request_key=str(uuid4()), occurred_on=when, actual_minutes=minutes,
                outcome="完成", completed=True, created_at=now,
            ))
        for when in (WEEK_A, WEEK_B):
            finding_id = str(uuid4())
            db.add(PersonalFinding(
                id=finding_id, user_id=OWNER,
                identity_key=f"round20-{when}", kind="atomic", current_revision=1,
                status="confirmed", created_at=now, updated_at=now,
            ))
            db.add(PersonalFindingVersion(
                finding_id=finding_id, revision=1, user_id=OWNER,
                statement=f"{when} 的认知", category="self_report", modality="assertion",
                known_from=datetime(when.year, when.month, when.day, tzinfo=UTC),
                status_snapshot="confirmed",
                statement_hash=hashlib.sha256(f"{when}".encode()).hexdigest(),
            ))
        await db.flush()

        scoped = await reflection_loop.change_summary(db, OWNER, review_id=review_a.id)
        assert [item["date"] for item in scoped["actual_logs"]] == [WEEK_A.isoformat()]
        period_end = WEEK_A + timedelta(days=6)
        for item in scoped["cognition_changes"]:
            assert item["changed_at"]
            assert date.fromisoformat(item["changed_at"][:10]) <= period_end
        global_view = await reflection_loop.change_summary(db, OWNER)
        assert {item["date"] for item in global_view["actual_logs"]} == {
            WEEK_A.isoformat(), WEEK_B.isoformat(),
        }


async def test_synthesis_page_filters_pipeline_counts_and_keeps_level(session_factory):
    async with session_factory() as db:
        now = datetime.now(UTC)
        entries = [
            ("观察结论", synthesis.PIPELINE, "reflection"),
            ("待核对假设", synthesis.LOCAL_PIPELINE, "hypothesis"),
            ("非综合候选", "finding-kernel-1", "self_report"),
        ]
        for statement, pipeline, category in entries:
            identifier = str(uuid4())
            db.add(PersonalFinding(
                id=identifier, user_id=OWNER,
                identity_key=identifier, kind="atomic", current_revision=1,
                status="needs_review", created_at=now, updated_at=now,
            ))
            db.add(PersonalFindingVersion(
                finding_id=identifier, revision=1, user_id=OWNER,
                statement=statement, category=category, modality="assertion",
                known_from=now, pipeline_version=pipeline, status_snapshot="needs_review",
                statement_hash=hashlib.sha256(statement.encode()).hexdigest(),
            ))
        await db.flush()

        first = await synthesis.synthesize_page(db, OWNER, 0, 1)
        assert first["total"] == 2
        assert first["next_offset"] == 1
        assert len(first["items"]) == 1
        second = await synthesis.synthesize_page(db, OWNER, 1, 1)
        assert second["next_offset"] is None
        assert {item["level"] for item in first["items"] + second["items"]} == {
            "observation", "hypothesis",
        }
        assert all("非综合候选" != item["statement"] for item in first["items"] + second["items"])


async def test_omitted_counter_needs_explicit_id_bearing_acknowledgement():
    ids = ["counter-1", "counter-2"]
    acknowledged = synthesis._counter_acknowledged(
        ids, ["已核对反例：counter-1、counter-2；均不适用"],
    )
    assert acknowledged is True
    assert synthesis._counter_acknowledged(ids, ["有其他限制说明"]) is False
    assert synthesis._counter_acknowledged(ids, ["已核对反例：counter-1"]) is False
