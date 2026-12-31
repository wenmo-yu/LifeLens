"""M3/J6/K26: review feedback becomes a revisable, withdrawable candidate source."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_planning import PersonalPlan, PersonalPlanLog
from app.models.personal_reflection import PersonalReview, PersonalReviewFeedback
from app.runtime.store import check_write_scope
from app.services import personal_dependency as dependency
from app.services import personal_reflection as reflection
from app.services.intelligence import changes, findings
from app.services.intelligence import source_refs as refs

PIPELINE = "reflection-feedback-loop-1"
SOURCE_PREFIX = "review_feedback"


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
        "is_fact": False,
        "requires_confirmation": True,
        "source_kind": "user_feedback_reason",
    }


async def _latest(db: AsyncSession, owner: str, feedback_id: str) -> PersonalReviewFeedback | None:
    return await db.scalar(
        select(PersonalReviewFeedback)
        .where(
            PersonalReviewFeedback.user_id == owner,
            PersonalReviewFeedback.feedback_id == feedback_id,
            PersonalReviewFeedback.deleted_at.is_(None),
        )
        .order_by(PersonalReviewFeedback.revision.desc())
        .limit(1)
    )


async def _create_candidate(
    db: AsyncSession, owner: str, *, feedback_id: str, review_id: str,
    target_key: str, verdict: str, reason: str, revision: int,
) -> tuple[dict, str]:
    span_end = len(reason)
    finding = await findings.create(
        db, owner,
        refs=[{
            "kind": "review_feedback", "source_id": feedback_id,
            "source_version": str(revision), "span_start": 0, "span_end": span_end,
            "span_hash": refs.span_hash(reason, 0, span_end),
            "subject": "self", "role": "support",
            "category": "reflection", "modality": "assertion",
        }],
        statement=reason, category="reflection", modality="assertion",
        quality_state="experimental",
        effect_key=f"review-feedback:{feedback_id}:{revision}",
    )
    await dependency.register(
        db, owner, "review_feedback", feedback_id, str(revision),
        "finding", finding["finding_id"], finding["revision"], "analysis_input",
    )
    await db.flush()
    return finding, finding["finding_id"]


async def record_feedback(db: AsyncSession, owner: str, data) -> dict:
    """Persist one user judgment and optionally open a Finding for review."""
    await check_write_scope(db, owner)
    from app.services.intelligence import migration

    try:
        await migration.require_owner_ready(db, owner)
    except migration.OwnerMigrationRequired as exc:
        raise FeedbackError(str(exc)) from exc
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
        if (
            prior.deleted_at is not None
            or prior.review_id != data.review_id
            or prior.target_key != data.target_key
            or prior.verdict != data.verdict
            or prior.reason != data.reason
            or bool(data.create_candidate) != (prior.finding_id is not None)
        ):
            raise FeedbackError("本次保存请求已用于其他复盘反馈")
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
        finding, finding_id = await _create_candidate(
            db, owner, feedback_id=feedback_id, review_id=data.review_id,
            target_key=data.target_key, verdict=data.verdict, reason=data.reason,
            revision=1,
        )
        row.finding_id = finding_id
        await db.flush()
    return {"feedback": _view(row), "finding": finding, "replayed": False}


async def revise_feedback(
    db: AsyncSession, owner: str, feedback_id: str, data,
) -> dict:
    """K26: correct a feedback statement as a new immutable revision.

    The old revision's derived Finding is invalidated through SourceChange
    (needs_revalidation), never silently rewritten; the new revision enters the
    same exact-evidence Finding entry with an explicit provenance revision.
    """
    await check_write_scope(db, owner)
    from app.services.intelligence import migration

    try:
        await migration.require_owner_ready(db, owner)
    except migration.OwnerMigrationRequired as exc:
        raise FeedbackError(str(exc)) from exc
    latest = await _latest(db, owner, feedback_id)
    if latest is None:
        raise LookupError("找不到该复盘反馈")
    existing = await db.scalar(
        select(PersonalReviewFeedback).where(
            PersonalReviewFeedback.user_id == owner,
            PersonalReviewFeedback.request_key == str(data.request_key),
        )
    )
    if existing is not None:
        if (
            existing.feedback_id != feedback_id
            or existing.deleted_at is not None
            or existing.verdict != data.verdict
            or existing.reason != data.reason
            or bool(data.create_candidate) != (existing.finding_id is not None)
        ):
            raise FeedbackError("本次修正请求已用于其他反馈内容")
        return {"feedback": _view(existing), "finding": None, "replayed": True}

    revision = latest.revision + 1
    from app.services.intelligence.source_changes import SourceChange, propagate

    await propagate(db, SourceChange(
        owner=owner, kind=SOURCE_PREFIX, source_id=feedback_id,
        change_kind="correct",
        old_version=str(latest.revision), new_version=str(revision),
        refs=(f"{SOURCE_PREFIX}:{feedback_id}:{latest.revision}",),
        citation_ids={SOURCE_PREFIX: [feedback_id]},
        reason="复盘反馈已修正",
    ))
    row = PersonalReviewFeedback(
        id=str(uuid4()), user_id=owner, request_key=str(data.request_key),
        feedback_id=feedback_id, review_id=latest.review_id,
        target_key=latest.target_key, verdict=data.verdict, reason=data.reason,
        revision=revision, created_at=datetime.now(UTC),
    )
    db.add(row)
    await db.flush()
    finding = None
    if data.create_candidate:
        finding, finding_id = await _create_candidate(
            db, owner, feedback_id=feedback_id, review_id=latest.review_id,
            target_key=latest.target_key, verdict=data.verdict, reason=data.reason,
            revision=revision,
        )
        row.finding_id = finding_id
        await db.flush()
    return {"feedback": _view(row), "finding": finding, "replayed": False}


async def withdraw_feedback(db: AsyncSession, owner: str, feedback_id: str) -> dict:
    """K26: withdraw a feedback source and erase its derived copies."""
    await check_write_scope(db, owner)
    rows = list(await db.scalars(
        select(PersonalReviewFeedback).where(
            PersonalReviewFeedback.user_id == owner,
            PersonalReviewFeedback.feedback_id == feedback_id,
            PersonalReviewFeedback.deleted_at.is_(None),
        )
    ))
    if not rows:
        raise LookupError("找不到该复盘反馈")
    revisions = sorted(row.revision for row in rows)
    from app.services.intelligence.source_changes import SourceChange, propagate

    await propagate(db, SourceChange(
        owner=owner, kind=SOURCE_PREFIX, source_id=feedback_id,
        change_kind="erase",
        refs=tuple(f"{SOURCE_PREFIX}:{feedback_id}:{rev}" for rev in revisions),
        citation_ids={SOURCE_PREFIX: [feedback_id]},
        reason="复盘反馈已撤回",
    ))
    now = datetime.now(UTC)
    for row in rows:
        row.deleted_at = now
    await db.flush()
    return {
        "feedback_id": feedback_id, "withdrawn": True,
        "revisions": len(rows), "withdrawn_revision": max(revisions),
    }


async def change_summary(
    db: AsyncSession, owner: str, *, review_id: str | None = None, purpose: str = "review"
) -> dict:
    """Separate the five review sources (C4/K26), never mixing facts and guesses."""
    if purpose not in {"review", "export"}:
        raise FeedbackError("未知的复盘用途")
    feed = await changes.change_feed(db, owner, limit=100)
    selected_review = None
    if review_id is not None:
        selected_review = await reflection.read_review(db, owner, review_id)
    query = select(PersonalReviewFeedback).where(
        PersonalReviewFeedback.user_id == owner,
        PersonalReviewFeedback.deleted_at.is_(None),
    )
    if review_id is not None:
        query = query.where(PersonalReviewFeedback.review_id == review_id)
    all_rows = list((await db.scalars(
        query.order_by(PersonalReviewFeedback.created_at)
    )).all())
    latest_revision: dict[str, int] = {}
    for row in all_rows:
        latest_revision[row.feedback_id] = max(
            latest_revision.get(row.feedback_id, 0), row.revision,
        )
    rows = [
        row for row in all_rows
        if row.revision == latest_revision.get(row.feedback_id, row.revision)
    ]
    if selected_review is not None:
        # A specified review is a period boundary: global recent changes are
        # a separate module, never this review's input or fact layer.
        start, end = selected_review.period_start, selected_review.period_end
        feed = {
            **feed,
            "items": [
                item for item in feed["items"]
                if item.get("changed_at")
                and start <= datetime.fromisoformat(item["changed_at"]).date() <= end
            ],
        }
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
    if selected_review is not None:
        logs = [
            (log, week) for log, week in logs
            if selected_review.period_start <= log.occurred_on <= selected_review.period_end
        ]

    review_query = select(PersonalReview).where(
        PersonalReview.user_id == owner,
        PersonalReview.deleted_at.is_(None),
    )
    if review_id is not None:
        review_query = review_query.where(PersonalReview.id == review_id)
    reviews = (await db.scalars(
        review_query.order_by(PersonalReview.period_start.desc(), PersonalReview.revision.desc())
        .limit(20)
    )).all()
    original_plan = []
    model_inferred_causes: list[dict] = []
    model_suggested_adjustments: list[dict] = []
    user_suggested_adjustments: list[dict] = []
    for review in reviews:
        snapshot = review.input_snapshot or {}
        for plan in snapshot.get("plans", []):
            if isinstance(plan, dict):
                original_plan.append({
                    "review_id": review.id, "kind": "plan", "plan_id": plan.get("id"),
                    "week_start": plan.get("week_start"), "revision": plan.get("revision"),
                    "status": plan.get("status"), "is_plan": True,
                })
        for goal in snapshot.get("goals", []):
            if isinstance(goal, dict):
                original_plan.append({
                    "review_id": review.id, "kind": "goal", "goal_id": goal.get("id"),
                    "revision": goal.get("revision"), "is_plan": True,
                })
        for decision in snapshot.get("decisions", []):
            if isinstance(decision, dict):
                original_plan.append({
                    "review_id": review.id, "kind": "decision",
                    "decision_id": decision.get("id"),
                    "revision": decision.get("revision"), "is_plan": True,
                })
        if review.next_adjustment:
            user_suggested_adjustments.append({
                "review_id": review.id, "revision": review.revision,
                "text": review.next_adjustment, "is_fact": False,
                "requires_confirmation": True, "source_kind": "user_suggestion",
            })
        advice = snapshot.get("model_advice")
        if isinstance(advice, dict):
            for item in advice.get("observations", []):
                if isinstance(item, str) and item:
                    model_inferred_causes.append({
                        "review_id": review.id, "text": item,
                        "is_fact": False, "requires_confirmation": True,
                        "enters_formal_knowledge": False,
                        "source_kind": "model_inference",
                        "note": (
                            "模型推断的可能原因，不是用户反馈或已确认事实；"
                            "不得直接进入正式知识"
                        ),
                    })
            for item in advice.get("next_steps", []):
                if isinstance(item, str) and item:
                    model_suggested_adjustments.append({
                        "review_id": review.id, "text": item,
                        "is_fact": False, "requires_confirmation": True,
                        "enters_formal_knowledge": False,
                        "source_kind": "model_suggestion",
                    })
    if purpose == "export":
        # Export checks every layer that will be returned, including reviews
        # that carry no feedback at all.
        seen_reviews: set[str] = set()
        for review in reviews:
            if review.id in seen_reviews:
                continue
            seen_reviews.add(review.id)
            await reflection.require_review_disclosure(db, owner, review)
    feedback_views = [_view(row) for row in rows]
    return {
        "level": "local_aggregation",
        "pipeline": PIPELINE,
        "is_semantic_synthesis": False,
        "purpose": purpose,
        "review_id": review_id,
        "cognition_changes": feed["items"],
        "coverage": feed["coverage"],
        "user_feedback": feedback_views,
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
        "original_plan": original_plan,
        "user_suggested_adjustments": user_suggested_adjustments,
        "model_inferred_causes": model_inferred_causes,
        "model_suggested_adjustments": model_suggested_adjustments,
        "source_layers": {
            "original_plan": "goals/decisions/plans frozen in the review snapshot",
            "actual_effort_and_outcome": "personal_plan_logs ledger facts (is_fact=True)",
            "user_feedback_reason": (
                "PersonalReviewFeedback revisions (is_fact=False, needs confirmation)"
            ),
            "model_inferred_cause": "review.input_snapshot.model_advice (never formal knowledge)",
            "suggested_adjustment": "user next_adjustment vs model next_steps, kept separate",
        },
        "note": "实际投入是已发生的事实；模型原因与用户反馈仅为待核对候选。",
    }
