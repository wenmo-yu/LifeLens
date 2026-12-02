from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.routes.personal_records import Auth, PrivateJSONResponse, Session, personal_owner
from app.schemas.personal_week import WeekActual, WeekAdjustment, WeekCapacity, WeekPlan, WeekRead
from app.services import personal_week as weeks
from app.services.personal_record import RecordConflict

router = APIRouter(prefix="/personal/weeks", default_response_class=PrivateJSONResponse)


def _check_week(week: date) -> None:
    if week.weekday() != 0 or week > date.max - timedelta(days=14):
        raise HTTPException(422, "请选择这一周的星期一")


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
    _check_week(week)
    owner = await personal_owner(db, authorization, "read")
    try:
        return await weeks.read_week(db, owner, week, revision)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.put("/{week}/capacity")
async def put_capacity(
    week: date,
    payload: WeekCapacity,
    db: Session,
    authorization: Auth = None,
) -> WeekRead:
    _check_week(week)
    owner = await personal_owner(db, authorization, "write")
    return await _save(db, weeks.set_capacity, owner, week, payload)


@router.put("/{week}/plan")
async def put_plan(
    week: date,
    payload: WeekPlan,
    db: Session,
    authorization: Auth = None,
) -> WeekRead:
    _check_week(week)
    owner = await personal_owner(db, authorization, "write")
    return await _save(db, weeks.save_plan, owner, week, payload)


@router.post("/{week}/actual")
async def post_actual(
    week: date,
    payload: WeekActual,
    db: Session,
    authorization: Auth = None,
) -> WeekRead:
    _check_week(week)
    owner = await personal_owner(db, authorization, "write")
    return await _save(db, weeks.log_action, owner, week, payload)


@router.post("/{week}/adjustment")
async def post_adjustment(
    week: date,
    payload: WeekAdjustment,
    db: Session,
    authorization: Auth = None,
) -> WeekRead:
    _check_week(week)
    owner = await personal_owner(db, authorization, "write")
    return await _save(db, weeks.save_adjustment, owner, week, payload)
