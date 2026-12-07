"""Private, explicit authorization for personal model requests."""

import asyncio
import json
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.api.routes.personal_records import Auth, PrivateJSONResponse, Session, personal_principal
from app.schemas.personal_interview import InterviewRead
from app.schemas.personal_model import (
    AdoptedCandidate,
    DecisionAnalysisAdoption,
    ExtractAdoption,
    FollowupOutput,
    ManualAnalysisAdoption,
    ModelConsent,
    ModelPreview,
    ModelSelection,
    PlanAdoption,
    ReviewAdoption,
    StagePlanAdoption,
)
from app.schemas.personal_planning import DecisionModelTaskRead, PlanRead
from app.schemas.personal_reflection import ArtifactRead
from app.security.auth import Principal
from app.services import personal_model as model
from app.services import personal_ranking as ranking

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
    manage = "manage" in actor.scopes
    return {
        "available": manage and model.capability() is not None,
        "ranking": [
            operation for operation in ranking.OPERATIONS if manage and ranking.target(operation)
        ],
    }


@router.post("/model-tasks/preview", response_model=ModelPreview)
async def preview(payload: ModelSelection, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.preview, db, actor, payload)


@router.post("/model-tasks", response_model=DecisionModelTaskRead)
async def authorize(payload: ModelConsent, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.authorize, db, actor, payload)


@router.get("/model-tasks/{task_id}")
async def recover(task_id: UUID, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.recover, db, actor, str(task_id))


@router.get("/model-tasks/{task_id}/stream")
async def stream(task_id: UUID, request: Request, db: Session, authorization: Auth = None):
    identifier = str(task_id)
    actor = await personal_principal(db, authorization, "manage")
    await _apply(model.recoverable_task, db, actor, identifier)
    await db.rollback()

    async def events():
        previous, sequence = None, 0
        for tick in range(90):
            if await request.is_disconnected():
                return
            try:
                principal = await personal_principal(db, authorization, "manage")
                task = await model.recoverable_task(db, principal, identifier)
                status = model.public_status(task)
            except (HTTPException, LookupError):
                return
            finally:
                await db.rollback()
            if status != previous:
                sequence += 1
                payload = json.dumps({
                    "run_id": identifier, "seq": sequence, "event_type": "model.status",
                    "data": {"status": status},
                })
                yield f"id: {sequence}\nevent: model.status\ndata: {payload}\n\n"
                previous = status
            elif tick % 20 == 0:
                yield ": heartbeat\n\n"
            if status not in model.ACTIVE_TASK_STATUSES | {"ready"}:
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(events(), media_type="text/event-stream", headers={
        "Cache-Control": "no-store", "X-Accel-Buffering": "no",
    })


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


@router.post("/model-tasks/{task_id}/manual-analysis", response_model=ArtifactRead)
async def adopt_manual_analysis(
    task_id: UUID, payload: ManualAnalysisAdoption, db: Session, authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.adopt_manual_analysis, db, actor, str(task_id), payload)


@router.post("/model-tasks/{task_id}/stage-plan")
async def adopt_stage_plan(
    task_id: UUID, payload: StagePlanAdoption, db: Session, authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    result = await _apply(model.adopt_stage_plan, db, actor, str(task_id), payload)
    return {
        "artifact": ArtifactRead.model_validate(result["artifact"]),
        "plan": PlanRead.model_validate(result["plan"]),
    }


@router.post("/model-tasks/{task_id}/decision-analysis", response_model=ArtifactRead)
async def adopt_decision_analysis(
    task_id: UUID, payload: DecisionAnalysisAdoption, db: Session, authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    return await _apply(model.adopt_decision_analysis, db, actor, str(task_id), payload)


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
    role: Annotated[str | None, Query(max_length=32)] = None,
    branch: Annotated[str | None, Query(max_length=128)] = None,
    query: Annotated[str | None, Query(max_length=200)] = None,
    since: date | None = None,
    until: date | None = None,
    only_unprocessed: Annotated[bool, Query()] = False,
    authorization: Auth = None,
):
    actor: Principal = await personal_principal(db, authorization, "manage")
    try:
        rows, total, summary = await model.import_message_page(
            db, actor.user_id, str(batch_id), offset, limit,
            role=role, branch=branch, query=query, since=since, until=until,
            only_unprocessed=only_unprocessed,
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {
        "items": [
            {"id": row.id, "content": row.content, "occurred_at": row.occurred_at,
             "role": row.role, "branch": row.branch, "identity": row.identity}
            for row in rows
        ],
        "total": total,
        "next_offset": offset + limit if offset + limit < total else None,
        "summary": summary,
    }
