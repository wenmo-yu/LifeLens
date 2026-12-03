"""Private, explicit authorization for personal model requests."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

from app.api.routes.personal_records import Auth, PrivateJSONResponse, Session, personal_principal
from app.schemas.personal_interview import InterviewRead
from app.schemas.personal_model import (
    AdoptedCandidate,
    ExtractAdoption,
    FollowupOutput,
    ModelConsent,
    ModelPreview,
    ModelSelection,
    PlanAdoption,
    ReviewAdoption,
)
from app.schemas.personal_planning import DecisionModelTaskRead, PlanRead
from app.schemas.personal_reflection import ArtifactRead
from app.security.auth import Principal
from app.services import personal_model as model

router = APIRouter(prefix="/personal", default_response_class=PrivateJSONResponse)


async def _apply(action, *args):
    try:
        return await action(*args)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (model.Conflict, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/model-tasks/capability")
async def capability(db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "read")
    return {"available": "manage" in actor.scopes and model.capability() is not None}


@router.post("/model-tasks/preview", response_model=ModelPreview)
async def preview(payload: ModelSelection, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.preview, db, actor.user_id, payload)


@router.post("/model-tasks", response_model=DecisionModelTaskRead)
async def authorize(payload: ModelConsent, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.authorize, db, actor, payload)


@router.post("/model-tasks/{task_id}/run")
async def execute(task_id: UUID, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.execute, db, actor, str(task_id))


@router.post("/model-tasks/{task_id}/revoke", response_model=DecisionModelTaskRead)
async def revoke(task_id: UUID, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.revoke, db, actor, str(task_id))


@router.post("/model-tasks/{task_id}/followup", response_model=InterviewRead)
async def adopt_followup(
    task_id: UUID, payload: FollowupOutput, db: Session, authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.adopt_followup, db, actor, str(task_id), payload)


@router.post("/model-tasks/{task_id}/plan", response_model=PlanRead)
async def adopt_plan(
    task_id: UUID, payload: PlanAdoption, db: Session, authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.adopt_plan, db, actor, str(task_id), payload)


@router.post("/model-tasks/{task_id}/review-report", response_model=ArtifactRead)
async def adopt_review(
    task_id: UUID, payload: ReviewAdoption, db: Session, authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.adopt_review, db, actor, str(task_id), payload.result)


@router.post("/model-tasks/{task_id}/extraction", response_model=list[AdoptedCandidate])
async def adopt_extraction(
    task_id: UUID, payload: ExtractAdoption, db: Session, authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.adopt_extraction, db, actor, str(task_id), payload)


@router.get("/model-imports/{batch_id}/messages")
async def import_messages(
    batch_id: UUID,
    db: Session,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    limit: Annotated[int, Query(ge=1, le=40)] = 20,
    authorization: Auth = None,
):
    actor: Principal = await personal_principal(db, authorization, "manage")
    try:
        rows = await model.import_messages(
            db, actor.user_id, str(batch_id), offset=offset, limit=limit + 1,
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {
        "items": [
            {"id": row.id, "content": row.content, "occurred_at": row.occurred_at}
            for row in rows[:limit]
        ],
        "next_offset": offset + limit if len(rows) > limit else None,
    }
