from datetime import date
from functools import partial
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.routes.personal_records import Auth, PrivateJSONResponse, Session, personal_owner
from app.schemas.personal_week import (
    CalendarInput,
    CalendarRead,
    WeekActual,
    WeekActualWithdrawal,
    WeekAdjustment,
    WeekCapacity,
    WeekPlan,
    WeekRead,
)
from app.services import personal_calendar as calendar
from app.services import personal_week as weeks
from app.services.personal_record import RecordConflict

router = APIRouter(prefix="/personal/weeks", default_response_class=PrivateJSONResponse)


@router.get("/calendar")
async def read_calendar(
    db: Session, authorization: Auth = None, day: date | None = None,
) -> CalendarRead:
    owner = await personal_owner(db, authorization, "read")
    try:
        return await calendar.settings(db, owner, day)
    except calendar.InvalidWeek as exc:
        raise HTTPException(422, str(exc)) from exc


@router.put("/calendar")
async def save_calendar(payload: CalendarInput, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await calendar.save(db, owner, payload)
        await db.commit()
        return result
    except calendar.InvalidWeek as exc:
        raise HTTPException(422, str(exc)) from exc


async def _save(db: Session, command, owner: str, week: date, payload) -> WeekRead:
    try:
        result = await command(db, owner, week, payload)
        await db.commit()
        return result
    except RecordConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{week}")
async def get_week(
    week: date,
    db: Session,
    authorization: Auth = None,
    revision: Annotated[int | None, Query(ge=1)] = None,
) -> WeekRead:
    owner = await personal_owner(db, authorization, "read")
    try:
        return await weeks.read_week(db, owner, week, revision)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except calendar.InvalidWeek as exc:
        raise HTTPException(422, str(exc)) from exc


@router.put("/{week}/capacity")
async def put_capacity(
    week: date,
    payload: WeekCapacity,
    db: Session,
    authorization: Auth = None,
) -> WeekRead:
    owner = await personal_owner(db, authorization, "write")
    return await _save(db, weeks.set_capacity, owner, week, payload)


@router.put("/{week}/plan")
async def put_plan(
    week: date,
    payload: WeekPlan,
    db: Session,
    authorization: Auth = None,
) -> WeekRead:
    owner = await personal_owner(db, authorization, "write")
    return await _save(db, weeks.save_plan, owner, week, payload)


@router.post("/{week}/actual")
async def post_actual(
    week: date,
    payload: WeekActual,
    db: Session,
    authorization: Auth = None,
) -> WeekRead:
    owner = await personal_owner(db, authorization, "write")
    return await _save(db, weeks.log_action, owner, week, payload)


@router.put("/{week}/actual/{entry}")
async def correct_actual(
    week: date, entry: int, payload: WeekActual, db: Session, authorization: Auth = None,
) -> WeekRead:
    owner = await personal_owner(db, authorization, "write")
    command = partial(weeks.log_action, supersedes_revision=entry)
    return await _save(db, command, owner, week, payload)


@router.post("/{week}/actual/{entry}/withdraw")
async def withdraw_actual(
    week: date, entry: int, payload: WeekActualWithdrawal, db: Session, authorization: Auth = None,
) -> WeekRead:
    owner = await personal_owner(db, authorization, "write")
    return await _save(db, partial(weeks.withdraw_log, entry=entry), owner, week, payload)


@router.post("/{week}/adjustment")
async def post_adjustment(
    week: date,
    payload: WeekAdjustment,
    db: Session,
    authorization: Auth = None,
) -> WeekRead:
    owner = await personal_owner(db, authorization, "write")
    return await _save(db, weeks.save_adjustment, owner, week, payload)
