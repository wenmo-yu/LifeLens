"""Private, resumable personal interview endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.routes.personal_records import Auth, PrivateJSONResponse, Session, personal_owner
from app.schemas.personal_interview import (
    InterviewAnswerInput,
    InterviewInput,
    InterviewRead,
    InterviewStatusInput,
)
from app.services import personal_interview as interviews
from app.services.intelligence import interview_policy as interview_policy

router = APIRouter(prefix="/personal", default_response_class=PrivateJSONResponse)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc))
    return HTTPException(409, str(exc))


async def _save(db, command, owner: str, *args):
    try:
        result = await command(db, owner, *args)
        await db.commit()
        return result
    except (interviews.InterviewConflict, ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.get("/interviews", response_model=list[InterviewRead])
async def list_interviews(db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    return await interviews.list_interviews(db, owner)


@router.post("/interviews", status_code=201, response_model=InterviewRead)
async def create_interview(
    payload: InterviewInput, db: Session, authorization: Auth = None,
):
    return await _save(
        db, interviews.create_interview,
        await personal_owner(db, authorization, "write"), payload,
    )


@router.get("/interviews/{interview_id}", response_model=InterviewRead)
async def read_interview(
    interview_id: str, db: Session, authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await interviews.read_interview(db, owner, interview_id)
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/interviews/{interview_id}/answer", response_model=InterviewRead)
async def answer_interview_question(
    interview_id: str,
    payload: InterviewAnswerInput,
    db: Session,
    authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await interviews.answer_question(db, owner, interview_id, payload)
        await interview_policy.accept_answer(db, owner, interview_id, payload.question_id)
        await db.commit()
        return result
    except (interviews.InterviewConflict, ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/interviews/{interview_id}/status", response_model=InterviewRead)
async def change_interview_status(
    interview_id: str,
    payload: InterviewStatusInput,
    db: Session,
    authorization: Auth = None,
):
    return await _save(
        db, interviews.set_status,
        await personal_owner(db, authorization, "write"), interview_id, payload,
    )


@router.delete("/interviews/{interview_id}", status_code=204, response_class=Response)
async def delete_interview(
    interview_id: UUID, revision: Annotated[int, Query(ge=1)], db: Session,
    authorization: Auth = None,
) -> Response:
    await _save(
        db, interviews.forget_interview,
        await personal_owner(db, authorization, "delete"), str(interview_id), revision,
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
