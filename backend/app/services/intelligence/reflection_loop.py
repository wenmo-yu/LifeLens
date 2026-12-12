"""M3/J6: review feedback becomes a revisable candidate, never a silent fact."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_planning import PersonalPlan, PersonalPlanLog
from app.models.personal_reflection import PersonalReviewFeedback
from app.services import personal_dependency as dependency
from app.services import personal_reflection as reflection
from app.services.intelligence import changes, findings
from app.services.intelligence import source_refs as refs

PIPELINE = "reflection-feedback-loop-1"


class FeedbackError(ValueError):
    pass


def _view(row: PersonalReviewFeedback) -> dict:
    return {
        "id": row.id,
        "feedback_id": row.feedback_id,
        "revision": row.revision,
        "review_id": row.review_id,
        "target_key": row.target_key,
        "verdict": row.verdict,
        "reason": row.reason,
        "finding_id": row.finding_id,
        "source_ref": f"review_feedback:{row.feedback_id}:{row.revision}",
        "created_at": row.created_at.isoformat(),
    }


async def record_feedback(db: AsyncSession, owner: str, data) -> dict:
    """Persist one user judgment and optionally open a Finding for review."""
    review = await reflection.read_review(db, owner, data.review_id)
    if review.status != "confirmed":
        raise FeedbackError("请先确认该复盘")
    prior = await db.scalar(
        select(PersonalReviewFeedback).where(
            PersonalReviewFeedback.user_id == owner,
            PersonalReviewFeedback.request_key == str(data.request_key),
        )
    )
    if prior is not None:
        return {"feedback": _view(prior), "finding": None, "replayed": True}

    feedback_id = str(uuid4())
    row = PersonalReviewFeedback(
        id=str(uuid4()), user_id=owner, request_key=str(data.request_key),
        feedback_id=feedback_id, review_id=data.review_id,
        target_key=data.target_key, verdict=data.verdict, reason=data.reason,
        revision=1, created_at=datetime.now(UTC),
    )
    db.add(row)
    await db.flush()

    finding = None
    if data.create_candidate:
        span_end = len(data.reason)
        finding = await findings.create(
            db, owner,
            refs=[{
                "kind": "review_feedback", "source_id": feedback_id,
                "source_version": "1", "span_start": 0, "span_end": span_end,
                "span_hash": refs.span_hash(data.reason, 0, span_end),
                "subject": "self", "role": "support",
                "category": "reflection", "modality": "assertion",
            }],
            statement=data.reason, category="reflection", modality="assertion",
            quality_state="experimental",
            effect_key=f"review-feedback:{feedback_id}:1",
        )
        row.finding_id = finding["finding_id"]
        await dependency.register(
            db, owner, "review_feedback", feedback_id, "1",
            "finding", finding["finding_id"], finding["revision"], "analysis_input",
        )
        await db.flush()
    return {"feedback": _view(row), "finding": finding, "replayed": False}


async def change_summary(
    db: AsyncSession, owner: str, *, review_id: str | None = None, purpose: str = "review"
) -> dict:
    """Separate deterministic facts, user feedback and pending cognition changes."""
    if purpose not in {"review", "export"}:
        raise FeedbackError("未知的复盘用途")
    feed = await changes.change_feed(db, owner, limit=100)
    query = select(PersonalReviewFeedback).where(
        PersonalReviewFeedback.user_id == owner,
        PersonalReviewFeedback.deleted_at.is_(None),
    )
    if review_id is not None:
        query = query.where(PersonalReviewFeedback.review_id == review_id)
    rows = (await db.scalars(query.order_by(PersonalReviewFeedback.created_at))).all()
    if purpose == "export":
        for identifier in dict.fromkeys(row.review_id for row in rows):
            await reflection.require_review_disclosure(
                db, owner, await reflection.read_review(db, owner, identifier)
            )
    logs = (await db.execute(
        select(PersonalPlanLog, PersonalPlan.week_start)
        .join(PersonalPlan, PersonalPlan.id == PersonalPlanLog.plan_id)
        .where(
            PersonalPlan.user_id == owner,
            PersonalPlanLog.user_id == owner,
            PersonalPlanLog.withdrawn.is_(False),
        )
        .order_by(PersonalPlanLog.occurred_on.desc())
        .limit(100)
    )).all()
    return {
        "level": "local_aggregation",
        "pipeline": PIPELINE,
        "is_semantic_synthesis": False,
        "purpose": purpose,
        "review_id": review_id,
        "cognition_changes": feed["items"],
        "coverage": feed["coverage"],
        "user_feedback": [_view(row) for row in rows],
        "actual_logs": [
            {
                "id": log.id, "revision": log.revision, "plan_id": log.plan_id,
                "action_id": log.action_id, "date": log.occurred_on.isoformat(),
                "week": week.isoformat(), "actual_minutes": log.actual_minutes,
                "outcome": log.outcome, "completed": log.completed,
                "provenance": "ledger", "is_fact": True,
            }
            for log, week in logs
        ],
        "note": "真实投入是账本事实；模型原因与用户反馈仅为待核对候选。",
    }
