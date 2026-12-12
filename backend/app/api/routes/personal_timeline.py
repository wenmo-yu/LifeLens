from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import Date, String, and_, cast, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.routes.personal_records import Auth, PrivateJSONResponse, Session, personal_owner
from app.models.career_documents import CareerDossier
from app.models.personal_planning import (
    PersonalDecision,
    PersonalGoal,
    PersonalPlan,
    PersonalPlanLog,
)
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.models.personal_reflection import PersonalReview
from app.models.personal_week import PersonalWeekLog

router = APIRouter(prefix="/personal", default_response_class=PrivateJSONResponse)
EventType = Literal[
    "record", "claim", "target", "decision", "progress", "week_progress", "review", "career",
]


def _career_day(period: str | None) -> date | None:
    # The dossier period may be a fuzzy range. Only a complete date is usable for ordering.
    if not period:
        return None
    try:
        parsed = date.fromisoformat(period)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == period else None


@router.get("/timeline")
async def list_timeline(
    db: Session,
    authorization: Auth = None,
    kind: EventType | None = None,
    start: date | None = None,
    end: date | None = None,
    after: Annotated[str | None, Query(max_length=90)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
):
    owner = await personal_owner(db, authorization, "read")
    return await timeline_page(db, owner, kind=kind, start=start, end=end, after=after, limit=limit)


async def timeline_page(
    db: AsyncSession, owner: str, *, kind: str | None = None, start: date | None = None,
    end: date | None = None, after: str | None = None, limit: int = 30,
) -> dict:
    if start and end and start > end:
        raise HTTPException(422, "开始日期须早于或等于结束日期")
    dossier = await db.get(CareerDossier, owner) if kind in (None, "career") else None
    career = {
        item["id"]: item for item in (dossier.entries if dossier else [])
        if item.get("section") in {"education", "project", "work", "internship", "award",
                                  "research", "certificate", "volunteering"}
    }
    replacement = aliased(PersonalWeekLog)
    branches = [
        select(
            literal("record").label("kind"), PersonalRecord.id.label("id"),
            PersonalRecordVersion.event_date.label("day"),
            func.substr(PersonalRecordVersion.body, 1, 240).label("text"),
            PersonalRecord.id.label("source_id"),
            literal(None, type_=Date()).label("week"),
        ).join(PersonalRecordVersion, and_(
            PersonalRecordVersion.record_id == PersonalRecord.id,
            PersonalRecordVersion.revision == PersonalRecord.revision,
        )).where(PersonalRecord.user_id == owner, PersonalRecord.deleted_at.is_(None)),
        select(
            literal("claim"), PersonalClaim.id, PersonalClaimVersion.valid_from,
            func.substr(PersonalClaimVersion.context_excerpt, 1, 240),
            PersonalClaim.id, literal(None, type_=Date()),
        ).join(PersonalClaimVersion, and_(
            PersonalClaimVersion.claim_id == PersonalClaim.id,
            PersonalClaimVersion.revision == PersonalClaim.revision,
        )).where(
            PersonalClaim.user_id == owner,
            PersonalClaim.deleted_at.is_(None),
            PersonalClaimVersion.approval_status == "confirmed",
            PersonalClaimVersion.known_to.is_(None),
        ),
        select(
            literal("target"), PersonalGoal.id, PersonalGoal.target_date,
            func.substr(PersonalGoal.title, 1, 240),
            PersonalGoal.id, literal(None, type_=Date()),
        ).where(
            PersonalGoal.user_id == owner, PersonalGoal.deleted_at.is_(None),
            PersonalGoal.status.in_(("draft", "active", "paused")),
        ),
        select(
            literal("decision"), PersonalDecision.id, func.date(PersonalDecision.decided_at),
            func.substr(PersonalDecision.question, 1, 240),
            PersonalDecision.id, literal(None, type_=Date()),
        ).where(
            PersonalDecision.user_id == owner, PersonalDecision.deleted_at.is_(None),
            PersonalDecision.selected_option.is_not(None), PersonalDecision.decided_at.is_not(None),
        ),
        select(
            literal("progress"), PersonalPlanLog.id, PersonalPlanLog.occurred_on,
            func.substr(PersonalPlanLog.outcome, 1, 240),
            PersonalPlan.id, PersonalPlan.week_start,
        ).join(PersonalPlan, PersonalPlan.id == PersonalPlanLog.plan_id).where(
            PersonalPlanLog.user_id == owner, PersonalPlan.user_id == owner,
            PersonalPlan.deleted_at.is_(None),
            PersonalPlanLog.withdrawn.is_(False),
        ),
        select(
            literal("week_progress"), PersonalWeekLog.request_key, PersonalWeekLog.occurred_on,
            func.substr(PersonalWeekLog.outcome, 1, 240),
            cast(PersonalWeekLog.revision, String), PersonalWeekLog.week_start,
        ).where(
            PersonalWeekLog.user_id == owner,
            PersonalWeekLog.withdrawn.is_(False),
            ~select(replacement.revision).where(
                replacement.user_id == PersonalWeekLog.user_id,
                replacement.week_start == PersonalWeekLog.week_start,
                replacement.supersedes_revision == PersonalWeekLog.revision,
            ).exists(),
        ),
        select(
            literal("review"), PersonalReview.id, PersonalReview.period_end,
            func.substr(PersonalReview.findings, 1, 240),
            PersonalReview.id, literal(None, type_=Date()),
        ).where(
            PersonalReview.user_id == owner, PersonalReview.deleted_at.is_(None),
            PersonalReview.status == "confirmed",
        ),
    ]
    branches.extend(
        select(
            literal("career"), literal(identifier),
            literal(_career_day(item.get("period")), Date()),
            literal(item["title"][:240]), literal(identifier), literal(None, type_=Date()),
        )
        for identifier, item in career.items()
    )
    view = union_all(*branches).subquery()
    ordering_day = func.coalesce(cast(view.c.day, String), "")
    query = select(view)
    if kind:
        query = query.where(view.c.kind == kind)
    if start:
        query = query.where(view.c.day >= start)
    if end:
        query = query.where(view.c.day <= end)
    if after:
        try:
            day, last_kind, last_id = after.split(",", 2)
            if day and date.fromisoformat(day).isoformat() != day:
                raise ValueError("invalid cursor date")
        except ValueError as exc:
            raise HTTPException(422, "时间线分页标记无效") from exc
        query = query.where(or_(
            ordering_day < day,
            and_(ordering_day == day, or_(
                view.c.kind > last_kind,
                and_(view.c.kind == last_kind, view.c.id > last_id),
            )),
        ))
    rows = (await db.execute(
        query.order_by(ordering_day.desc(), view.c.kind, view.c.id).limit(limit + 1)
    )).mappings().all()
    cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        cursor = f"{last['day'] or ''},{last['kind']},{last['id']}"
    items = [dict(row) for row in rows[:limit]]
    claim_ids = [item["id"] for item in items if item["kind"] == "claim"]
    claim_refs = dict((await db.execute(select(
        PersonalClaim.id, PersonalClaimVersion.source_refs,
    ).join(PersonalClaimVersion, and_(
        PersonalClaimVersion.claim_id == PersonalClaim.id,
        PersonalClaimVersion.revision == PersonalClaim.revision,
    )).where(PersonalClaim.user_id == owner, PersonalClaim.id.in_(claim_ids)))).all())
    for item in items:
        entry = career.get(item["id"]) if item["kind"] == "career" else None
        item["time_basis"] = "planned" if item["kind"] == "target" else "recorded"
        item["period_label"] = entry.get("period") if entry else None
        item["source_refs"] = (
            [f"evidence:{reference}" for reference in entry.get("source_refs", [])]
            if entry else claim_refs.get(item["id"], []) if item["kind"] == "claim" else []
        )
    return {"items": items, "next_cursor": cursor}
