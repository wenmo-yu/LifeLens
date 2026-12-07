"""S3 目标、决策与多目标计划的私有工作区接口。"""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

from app.api.routes.personal_records import (
    Auth,
    PrivateJSONResponse,
    Session,
    personal_owner,
    personal_principal,
)
from app.schemas.personal_planning import (
    CareerActivation,
    CareerAdoption,
    DecisionCandidateRead,
    DecisionChoice,
    DecisionFollowupInput,
    DecisionInput,
    DecisionModelConsent,
    DecisionModelPreview,
    DecisionModelTaskRead,
    DecisionRead,
    GoalInput,
    GoalRead,
    GoalUpdate,
    PlanActivate,
    PlanDraftUpdate,
    PlanInput,
    PlanProgress,
    PlanProgressRead,
    PlanProgressUpdate,
    PlanRead,
    PlanStatusInput,
)
from app.services import personal_calendar as calendar
from app.services import personal_decision_model as decision_model
from app.services import personal_planning as planning

router = APIRouter(prefix="/personal", default_response_class=PrivateJSONResponse)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc))
    if isinstance(exc, calendar.InvalidWeek):
        return HTTPException(422, str(exc))
    return HTTPException(409, str(exc))


async def _save(db, command, owner: str, *args):
    try:
        result = await command(db, owner, *args)
        await db.commit()
        return result
    except (planning.PlanConflict, ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.get("/goals", response_model=list[GoalRead])
async def list_goals(db: Session, authorization: Auth = None):
    return await planning.list_goals(db, await personal_owner(db, authorization, "read"))


@router.post("/goals", status_code=201, response_model=GoalRead)
async def create_goal(payload: GoalInput, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "write")
    return await _save(db, planning.create_goal, owner, payload)


@router.get("/goals/{goal_id}", response_model=GoalRead)
async def read_goal(goal_id: str, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await planning.read_goal(db, owner, goal_id)
    except LookupError as exc:
        raise _error(exc) from exc


@router.patch("/goals/{goal_id}", response_model=GoalRead)
async def update_goal(goal_id: str, payload: GoalUpdate, db: Session, authorization: Auth = None):
    return await _save(
        db, planning.update_goal, await personal_owner(db, authorization, "write"),
        goal_id, payload,
    )


@router.delete("/goals/{goal_id}", status_code=204)
async def forget_goal(
    goal_id: str, db: Session, authorization: Auth = None,
    revision: Annotated[int, Query(ge=1)] = 1,
):
    await _save(
        db, planning.forget_goal, await personal_owner(db, authorization, "delete"),
        goal_id, revision,
    )


@router.get("/decisions", response_model=list[DecisionRead])
async def list_decisions(db: Session, authorization: Auth = None):
    return await planning.list_decisions(db, await personal_owner(db, authorization, "read"))


@router.post("/decisions", status_code=201, response_model=DecisionRead)
async def create_decision(payload: DecisionInput, db: Session, authorization: Auth = None):
    return await _save(
        db, planning.create_decision, await personal_owner(db, authorization, "write"), payload,
    )


@router.post(
    "/decisions/{decision_id}/candidate",
    response_model=DecisionCandidateRead,
)
async def propose_decision_candidate(
    decision_id: str, db: Session, authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await planning.decision_candidate(db, owner, decision_id)
    except (planning.PlanConflict, LookupError) as exc:
        raise _error(exc) from exc


@router.get("/decisions/candidate-capability")
async def decision_candidate_capability(db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "read")
    return {
        "offline_demo": planning.decision_demo_available(),
        "task_consent": "manage" in actor.scopes and decision_model.model_target() is not None,
    }


@router.get("/decisions/{decision_id}/model-preview", response_model=DecisionModelPreview)
async def preview_decision_model(decision_id: str, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "manage")
    try:
        return await decision_model.preview(db, owner, decision_id)
    except (decision_model.DecisionTaskConflict, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/decisions/{decision_id}/model-tasks", response_model=DecisionModelTaskRead)
async def authorize_decision_model(
    decision_id: str, payload: DecisionModelConsent, db: Session, authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    try:
        return await decision_model.authorize(db, actor, decision_id, payload)
    except (decision_model.DecisionTaskConflict, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/decision-model-tasks/{task_id}/run", response_model=DecisionCandidateRead)
async def execute_decision_model(task_id: UUID, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    try:
        return await decision_model.execute(db, actor, str(task_id))
    except (decision_model.DecisionTaskConflict, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/decision-model-tasks/{task_id}/revoke", response_model=DecisionModelTaskRead)
async def revoke_decision_model(task_id: UUID, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    try:
        return await decision_model.revoke(db, actor, str(task_id))
    except (decision_model.DecisionTaskConflict, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/decisions/{decision_id}/choice", response_model=DecisionRead)
async def choose_decision(
    decision_id: str, payload: DecisionChoice, db: Session, authorization: Auth = None,
):
    return await _save(
        db, planning.decide, await personal_owner(db, authorization, "write"),
        decision_id, payload,
    )


@router.post("/decisions/{decision_id}/followups", response_model=DecisionRead)
async def record_decision_followup(
    decision_id: str, payload: DecisionFollowupInput, db: Session, authorization: Auth = None,
):
    return await _save(
        db, planning.add_decision_followup, await personal_owner(db, authorization, "write"),
        decision_id, payload,
    )


@router.delete("/decisions/{decision_id}", status_code=204)
async def forget_decision(
    decision_id: str, db: Session, revision: Annotated[int, Query(ge=1)],
    authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "delete")
    await _save(db, planning.forget_decision, owner, decision_id, revision)


@router.get("/plans", response_model=list[PlanRead])
async def list_plans(
    db: Session, authorization: Auth = None,
    week: Annotated[date | None, Query()] = None,
):
    owner = await personal_owner(db, authorization, "read")
    try:
        if week is not None:
            await calendar.require_start(db, owner, week)
        return await planning.list_plans(db, owner, week=week)
    except calendar.InvalidWeek as exc:
        raise _error(exc) from exc


@router.get("/plans/{plan_id}", response_model=PlanRead)
async def read_plan(plan_id: str, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await planning.read_plan(db, owner, plan_id)
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/plans", status_code=201, response_model=PlanRead)
async def save_plan_draft(payload: PlanInput, db: Session, authorization: Auth = None):
    return await _save(
        db, planning.save_draft, await personal_owner(db, authorization, "write"), payload,
    )


@router.patch("/plans/draft", response_model=PlanRead)
async def update_plan_draft(payload: PlanDraftUpdate, db: Session, authorization: Auth = None):
    return await _save(
        db, planning.update_draft, await personal_owner(db, authorization, "write"), payload,
    )


@router.post("/plans/career-learning/activate", response_model=PlanRead)
async def activate_career_learning(
    payload: CareerActivation, db: Session, authorization: Auth = None,
):
    return await _save(
        db, planning.activate_career_learning,
        await personal_owner(db, authorization, "write"), payload,
    )


@router.post("/plans/{plan_id}/activate", response_model=PlanRead)
async def activate_plan(
    plan_id: str, payload: PlanActivate, db: Session, authorization: Auth = None,
):
    if payload.plan_id != plan_id:
        raise HTTPException(422, "计划 ID 不一致")
    return await _save(
        db, planning.activate, await personal_owner(db, authorization, "write"), payload,
    )


@router.post("/plans/{plan_id}/status", response_model=PlanRead)
async def change_plan_status(
    plan_id: str, payload: PlanStatusInput, db: Session, authorization: Auth = None,
):
    if payload.plan_id != plan_id:
        raise HTTPException(422, "计划 ID 不一致")
    return await _save(
        db, planning.change_status, await personal_owner(db, authorization, "write"), payload,
    )


@router.post("/plans/{plan_id}/progress", response_model=PlanRead)
async def log_plan_progress(
    plan_id: str, payload: PlanProgress, db: Session, authorization: Auth = None,
):
    if payload.plan_id != plan_id:
        raise HTTPException(422, "计划 ID 不一致")
    return await _save(
        db, planning.log_progress, await personal_owner(db, authorization, "write"), payload,
    )


@router.get("/plans/{plan_id}/progress", response_model=list[PlanProgressRead])
async def list_plan_progress(
    plan_id: str, db: Session, authorization: Auth = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await planning.list_progress(db, owner, plan_id, limit=limit, offset=offset)
    except LookupError as exc:
        raise _error(exc) from exc


@router.patch("/plans/{plan_id}/progress/{log_id}", response_model=PlanProgressRead)
async def amend_plan_progress(
    plan_id: str, log_id: str, payload: PlanProgressUpdate, db: Session,
    authorization: Auth = None,
):
    scope = "delete" if payload.entry is None else "write"
    return await _save(
        db, planning.amend_progress, await personal_owner(db, authorization, scope),
        plan_id, log_id, payload,
    )


@router.post("/plans/{plan_id}/adopt-learning", response_model=PlanRead)
async def adopt_learning(
    plan_id: str, payload: CareerAdoption, db: Session, authorization: Auth = None,
):
    if payload.plan_id != plan_id:
        raise HTTPException(422, "计划 ID 不一致")
    return await _save(
        db, planning.adopt_career_learning,
        await personal_owner(db, authorization, "write"), payload,
    )


@router.get("/plans/ledger/{week}")
async def read_ledger(week: date, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await planning.week_ledger_summary(db, owner, week)
    except calendar.InvalidWeek as exc:
        raise _error(exc) from exc
