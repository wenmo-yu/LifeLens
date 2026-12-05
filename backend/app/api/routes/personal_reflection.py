"""S4 周期复盘、产物中心与选择性迁移接口。"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.routes.personal_records import (
    Auth,
    PrivateJSONResponse,
    Session,
    personal_owner,
    personal_principal,
)
from app.schemas.personal_planning import DecisionModelConsent
from app.schemas.personal_reflection import (
    ArtifactEdit,
    ArtifactGenerate,
    ContextSelection,
    MigrationInput,
    ReviewInput,
    ReviewRevision,
    ReviewScheduleInput,
)
from app.services import personal_reflection as reflection
from app.services import personal_review_model

router = APIRouter(prefix="/personal", default_response_class=PrivateJSONResponse)
ConsentDays = Annotated[int, Query(ge=1, le=366)]


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc))
    return HTTPException(409, str(exc))


async def _save(db, command, owner: str, *args):
    try:
        result = await command(db, owner, *args)
        await db.commit()
        return result
    except (reflection.ReflectionConflict, ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.get("/reviews")
async def list_reviews(db: Session, authorization: Auth = None):
    return await reflection.list_reviews(db, await personal_owner(db, authorization, "read"))


@router.post("/reviews", status_code=201)
async def create_review(payload: ReviewInput, db: Session, authorization: Auth = None):
    return await _save(
        db, reflection.create_review, await personal_owner(db, authorization, "write"), payload,
    )


@router.get("/reviews/schedules")
async def list_review_schedules(db: Session, authorization: Auth = None):
    return await reflection.list_review_schedules(
        db, await personal_owner(db, authorization, "read")
    )


@router.post("/reviews/schedules", status_code=201)
async def save_review_schedule(
    payload: ReviewScheduleInput, db: Session, authorization: Auth = None,
):
    return await _save(
        db, reflection.save_review_schedule,
        await personal_owner(db, authorization, "write"), payload,
    )


@router.post("/reviews/{review_id}/revision")
async def revise_review(
    review_id: str, payload: ReviewRevision, db: Session, authorization: Auth = None,
):
    return await _save(
        db, reflection.revise_review, await personal_owner(db, authorization, "write"),
        review_id, payload,
    )


@router.get("/reviews/schedules/{schedule_id}/model-consent")
async def preview_schedule_model(
    schedule_id: str, db: Session, days: ConsentDays = 30, authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "manage")
    try:
        return await personal_review_model.preview(db, owner, schedule_id, days)
    except (LookupError, RuntimeError) as exc:
        raise _error(exc) from exc


@router.post("/reviews/schedules/{schedule_id}/model-consent")
async def authorize_schedule_model(
    schedule_id: str, payload: DecisionModelConsent, db: Session,
    days: ConsentDays = 30, authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    try:
        return await personal_review_model.change_grant(db, actor, schedule_id, days, payload)
    except (LookupError, RuntimeError) as exc:
        raise _error(exc) from exc


@router.delete("/reviews/schedules/{schedule_id}/model-consent")
async def revoke_schedule_model(schedule_id: str, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    try:
        return await personal_review_model.change_grant(db, actor, schedule_id, 30, None)
    except (LookupError, RuntimeError) as exc:
        raise _error(exc) from exc


@router.get("/reviews/{review_id}/freshness")
async def review_freshness(review_id: str, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await reflection.review_freshness(db, owner, review_id)
    except LookupError as exc:
        raise _error(exc) from exc


@router.get("/artifacts")
async def list_artifacts(db: Session, authorization: Auth = None):
    return await reflection.list_artifacts(db, await personal_owner(db, authorization, "read"))


@router.post("/artifacts", status_code=201)
async def generate_artifact(
    payload: ArtifactGenerate, db: Session, authorization: Auth = None,
):
    return await _save(
        db, reflection.generate_artifact, await personal_owner(db, authorization, "write"),
        payload,
    )


@router.post("/artifacts/context-preview")
async def preview_context_pack(payload: ContextSelection, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await reflection.preview_context_pack(db, owner, payload)
    except (reflection.ReflectionConflict, LookupError) as exc:
        raise _error(exc) from exc


@router.get("/artifacts/{artifact_id}")
async def read_artifact(
    artifact_id: str, db: Session, authorization: Auth = None,
    version: Annotated[int | None, Query(ge=1)] = None,
):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await reflection.read_artifact(db, owner, artifact_id, version)
    except LookupError as exc:
        raise _error(exc) from exc


@router.patch("/artifacts/{artifact_id}")
async def edit_artifact(
    artifact_id: str, payload: ArtifactEdit, db: Session, authorization: Auth = None,
):
    return await _save(
        db, reflection.edit_artifact, await personal_owner(db, authorization, "write"),
        artifact_id, payload,
    )


@router.get("/artifacts/{artifact_id}/export")
async def export_artifact(
    artifact_id: str, db: Session, authorization: Auth = None,
    version: Annotated[int | None, Query(ge=1)] = None,
    export_format: Annotated[str, Query(alias="format", pattern="^(md|json)$")] = "md",
):
    owner = await personal_owner(db, authorization, "export")
    try:
        artifact = await reflection.read_artifact(db, owner, artifact_id, version)
        await reflection.check_artifact_export(db, owner, artifact)
        content, media_type = reflection.render_artifact(artifact, export_format)
    except (LookupError, reflection.ReflectionConflict) as exc:
        raise _error(exc) from exc
    return Response(
        content=content,
        media_type=media_type,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/artifacts/{artifact_id}", status_code=204)
async def forget_artifact(artifact_id: str, db: Session, authorization: Auth = None):
    await _save(
        db, reflection.forget_artifact, await personal_owner(db, authorization, "delete"),
        artifact_id,
    )


@router.post("/migrations/preview", status_code=201)
async def preview_migration(
    payload: MigrationInput, db: Session, authorization: Auth = None,
):
    return await _save(
        db, reflection.preview_migration, await personal_owner(db, authorization, "write"),
        payload,
    )


@router.get("/migrations")
async def list_migrations(db: Session, authorization: Auth = None):
    return await reflection.list_migrations(db, await personal_owner(db, authorization, "read"))


@router.post("/migrations/{batch_id}/commit")
async def commit_migration(
    batch_id: str, db: Session, authorization: Auth = None,
):
    return await _save(
        db, reflection.commit_migration, await personal_owner(db, authorization, "write"),
        batch_id,
    )
