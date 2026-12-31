"""One-click sample workspace for first-run onboarding.

The sample only loads into an empty workspace and stores an explicit manifest of
everything it created, so clearing removes the sample without touching any real
records the user adds later.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_dependency import PersonalDependency
from app.models.personal_planning import (
    PersonalDecision,
    PersonalGoal,
    PersonalPlan,
)
from app.models.personal_profile import (
    PersonalClaim,
    PersonalImportBatch,
)
from app.models.personal_record import PersonalRecord
from app.models.personal_reflection import PersonalArtifact, PersonalReview
from app.models.personal_sample import PersonalSampleWorkspace
from app.models.personal_week import PersonalWeek, PersonalWeekLog, PersonalWeekVersion
from app.runtime.store import check_write_scope
from app.schemas.personal_planning import GoalInput
from app.schemas.personal_profile import ClaimDraft
from app.schemas.personal_record import RecordInput
from app.schemas.personal_reflection import ReviewInput
from app.schemas.personal_week import (
    WeekActual,
    WeekCapacity,
    WeekPlan,
    WeekPlannedAction,
)
from app.services import personal_calendar as calendar
from app.services import personal_planning as planning
from app.services import personal_profile as profile
from app.services import personal_record as records
from app.services import personal_reflection as reflection
from app.services import personal_week as weeks


class SampleConflict(ValueError):
    """The workspace already contains user content."""


SAMPLE_SOURCE_NOTE = "示例工作区"
SAMPLE_RECORDS = (
    "【示例】昨天把访谈笔记整理成三条结论，其中两条可以直接放进下个迭代。",
    "【示例】发现上午 9 点到 11 点写东西最顺，下午开完会很难重新进入状态。",
    "【示例】答应朋友周末去爬山，但直到周三才想起这周还要交一份报告。",
)
SAMPLE_CLAIMS = (
    (
        "preferences.learning_method",
        "preference",
        "【示例】上午 9 点到 11 点是我最适合深度工作的时间段。",
        1,
    ),
    (
        "reflection.note",
        "reflection",
        "【示例】把决定和依据立刻记下来，比事后回忆更可靠。",
        0,
    ),
)
SAMPLE_GOAL_TITLE = "【示例】连续两周按计划记录真实投入"
SAMPLE_WEEK_GOAL = "【示例】整理三条访谈结论并完成作品原型"
SAMPLE_ACTIONS = (
    ("整理访谈结论", 90),
    ("搭出作品原型第一版", 120),
    ("写本周复盘", 30),
)
SAMPLE_REVIEW_FINDINGS = (
    "【示例】本周把 3 条记录整理出 2 条已确认陈述，并按 360 分钟容量安排了 "
    "3 条行动，已记录 75 分钟真实投入。"
)
SAMPLE_REVIEW_ADJUSTMENT = "【示例】下周把深度工作固定到上午，并提前确认已答应的外部安排。"


async def _has_blocking_content(db: AsyncSession, owner: str) -> bool:
    """Only personal records may already exist when the sample is loaded.

    Writing a first record is the natural first step of onboarding, so it must
    not lock the sample out. Sample load/clear only needs an empty goal, plan,
    profile, week, review and import space to stay safe and reversible.
    """
    queries = (
        select(PersonalClaim.id).where(
            PersonalClaim.user_id == owner, PersonalClaim.deleted_at.is_(None)
        ),
        select(PersonalGoal.id).where(
            PersonalGoal.user_id == owner, PersonalGoal.deleted_at.is_(None)
        ),
        select(PersonalDecision.id).where(
            PersonalDecision.user_id == owner, PersonalDecision.deleted_at.is_(None)
        ),
        select(PersonalPlan.id).where(
            PersonalPlan.user_id == owner, PersonalPlan.deleted_at.is_(None)
        ),
        select(PersonalReview.id).where(
            PersonalReview.user_id == owner, PersonalReview.deleted_at.is_(None)
        ),
        select(PersonalArtifact.version_id).where(
            PersonalArtifact.user_id == owner, PersonalArtifact.deleted_at.is_(None)
        ),
        select(PersonalImportBatch.id).where(
            PersonalImportBatch.user_id == owner, PersonalImportBatch.deleted_at.is_(None)
        ),
        select(PersonalWeek.user_id).where(PersonalWeek.user_id == owner),
    )
    for query in queries:
        if await db.scalar(query.limit(1)) is not None:
            return True
    return False


def _counts(manifest: dict) -> dict[str, int]:
    return {
        "records": len(manifest.get("records") or []),
        "claims": len(manifest.get("claims") or []),
        "goals": len(manifest.get("goals") or []),
        "actions": int(manifest.get("action_count") or 0),
        "reviews": len(manifest.get("reviews") or []),
    }


async def status(db: AsyncSession, owner: str) -> dict:
    row = await db.get(PersonalSampleWorkspace, owner)
    if row is not None:
        return {
            "loaded": True,
            "eligible": False,
            "week_start": (row.manifest or {}).get("week_start"),
            "counts": _counts(row.manifest or {}),
        }
    return {
        "loaded": False,
        "eligible": not await _has_blocking_content(db, owner),
        "week_start": None,
        "counts": None,
    }


async def load(db: AsyncSession, owner: str) -> dict:
    await check_write_scope(db, owner)
    existing = await db.get(PersonalSampleWorkspace, owner)
    if existing is not None:
        return {
            "loaded": True,
            "eligible": False,
            "week_start": (existing.manifest or {}).get("week_start"),
            "counts": _counts(existing.manifest or {}),
        }
    if await _has_blocking_content(db, owner):
        raise SampleConflict(
            "当前工作区已有目标、计划或档案内容，示例工作区只能载入到空白或只有个人记录的工作区。"
        )

    rules = await calendar.load(db, owner)
    now = datetime.now(UTC)
    today = rules.today(now)
    window = rules.window(today)
    week_start = window.week_start
    time_zone = window.time_zone

    created_records = []
    offset = len(SAMPLE_RECORDS) - 1
    for index, body in enumerate(SAMPLE_RECORDS):
        record = await records.create_record(
            db,
            owner,
            str(uuid4()),
            RecordInput(
                body=body,
                event_date=today - timedelta(days=offset - index),
                source_note=SAMPLE_SOURCE_NOTE,
            ),
        )
        created_records.append(record)

    created_claims = []
    for subject_key, kind, text, record_index in SAMPLE_CLAIMS:
        record = created_records[record_index]
        claim = await profile.create_claim(
            db,
            owner,
            ClaimDraft(
                subject_key=subject_key,
                kind=kind,
                value={"text": text},
                valid_from=record.event_date,
                date_precision="day",
                privacy_scope="personal",
                allowed_purposes=["self", "planning", "export"],
                source_refs=[f"record:{record.id}:{record.revision}"],
            ),
            approved=True,
            request_key=str(uuid4()),
        )
        created_claims.append(claim)

    goal = await planning.create_goal(
        db,
        owner,
        GoalInput(
            request_key=uuid4(),
            title=SAMPLE_GOAL_TITLE,
            domain="growth",
            priority=2,
            success_criteria="每周至少完成 2 条行动并记录真实分钟",
            target_date=today + timedelta(days=30),
            status="active",
        ),
    )

    week = await weeks.set_capacity(
        db,
        owner,
        week_start,
        WeekCapacity(
            revision=0,
            time_zone=time_zone,
            capacity_minutes=360,
            goal=SAMPLE_WEEK_GOAL,
            source_record_id=created_records[0].id,
        ),
    )
    week = await weeks.save_plan(
        db,
        owner,
        week_start,
        WeekPlan(
            revision=week.revision,
            actions=[
                WeekPlannedAction(title=title, planned_minutes=minutes)
                for title, minutes in SAMPLE_ACTIONS
            ],
        ),
    )
    first_action = week.actions[0].id
    week = await weeks.log_action(
        db,
        owner,
        week_start,
        WeekActual(
            revision=week.revision,
            request_key=uuid4(),
            action_id=first_action,
            occurred_on=today,
            actual_minutes=75,
            outcome="已整理两条结论，第三条等补一条访谈记录",
            completed=False,
        ),
    )

    review = await reflection.create_review(
        db,
        owner,
        ReviewInput(
            request_key=uuid4(),
            period_type="week",
            period_start=week_start,
            findings=SAMPLE_REVIEW_FINDINGS,
            next_adjustment=SAMPLE_REVIEW_ADJUSTMENT,
            status="confirmed",
        ),
    )

    manifest = {
        "version": 1,
        "week_start": week_start.isoformat(),
        "records": [{"id": str(item.id)} for item in created_records],
        "claims": [{"id": str(item.id)} for item in created_claims],
        "goals": [{"id": str(goal.id)}],
        "weeks": [week_start.isoformat()],
        "reviews": [{"id": str(review.id)}],
        "action_count": len(week.actions),
    }
    db.add(PersonalSampleWorkspace(user_id=owner, manifest=manifest, created_at=now))
    await db.flush()
    return {
        "loaded": True,
        "eligible": False,
        "week_start": week_start.isoformat(),
        "counts": _counts(manifest),
    }


async def purge_sample_workspaces(db: AsyncSession, owner: str) -> int:
    result = await db.execute(
        delete(PersonalSampleWorkspace).where(PersonalSampleWorkspace.user_id == owner)
    )
    return int(result.rowcount or 0)


async def clear(db: AsyncSession, owner: str) -> dict:
    await check_write_scope(db, owner)
    row = await db.get(PersonalSampleWorkspace, owner)
    if row is None:
        return {"cleared": False, "removed": {}}
    manifest = row.manifest or {}
    now = datetime.now(UTC)
    removed = {"records": 0, "claims": 0, "goals": 0, "weeks": 0, "reviews": 0}

    for item in manifest.get("reviews") or []:
        review = await db.scalar(
            select(PersonalReview).where(
                PersonalReview.id == item["id"],
                PersonalReview.user_id == owner,
                PersonalReview.deleted_at.is_(None),
            )
        )
        if review is None:
            continue
        await db.execute(
            delete(PersonalDependency).where(
                PersonalDependency.owner_id == owner,
                PersonalDependency.child_kind == "review",
                PersonalDependency.child_id == review.id,
            )
        )
        review.deleted_at = now
        removed["reviews"] += 1

    for raw_week in manifest.get("weeks") or []:
        week_day = date.fromisoformat(raw_week)
        await db.execute(
            delete(PersonalWeekLog).where(
                PersonalWeekLog.user_id == owner, PersonalWeekLog.week_start == week_day
            )
        )
        await db.execute(
            delete(PersonalWeekVersion).where(
                PersonalWeekVersion.user_id == owner, PersonalWeekVersion.week_start == week_day
            )
        )
        result = await db.execute(
            delete(PersonalWeek).where(
                PersonalWeek.user_id == owner, PersonalWeek.week_start == week_day
            )
        )
        removed["weeks"] += int(result.rowcount or 0)

    for item in manifest.get("goals") or []:
        goal = await db.scalar(
            select(PersonalGoal).where(
                PersonalGoal.id == item["id"],
                PersonalGoal.user_id == owner,
                PersonalGoal.deleted_at.is_(None),
            )
        )
        if goal is None:
            continue
        await planning.forget_goal(db, owner, goal.id, goal.revision)
        removed["goals"] += 1

    for item in manifest.get("claims") or []:
        claim = await db.scalar(
            select(PersonalClaim).where(
                PersonalClaim.id == item["id"],
                PersonalClaim.user_id == owner,
                PersonalClaim.deleted_at.is_(None),
            )
        )
        if claim is None:
            continue
        await profile.forget_claim(
            db, owner, claim.id, claim.revision, entity_revision=claim.revision
        )
        removed["claims"] += 1

    for item in manifest.get("records") or []:
        record = await db.scalar(
            select(PersonalRecord).where(
                PersonalRecord.id == item["id"],
                PersonalRecord.user_id == owner,
                PersonalRecord.deleted_at.is_(None),
            )
        )
        if record is None:
            continue
        await records.forget_record(db, owner, record.id, record.revision)
        removed["records"] += 1

    await db.delete(row)
    await db.flush()
    return {"cleared": True, "removed": removed}
