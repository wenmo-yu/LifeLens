"""S2 local source import endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.personal_records import PrivateJSONResponse, personal_owner
from app.core.database import get_session
from app.schemas.personal_import import (
    ImportBatchRead,
    ImportCommit,
    ImportCommitResult,
    ImportDraft,
    ImportPreview,
)
from app.services import personal_import as imports

router = APIRouter(prefix="/personal/imports", default_response_class=PrivateJSONResponse)
Session = Annotated[AsyncSession, Depends(get_session)]
Auth = Annotated[str | None, Header()]


def _error(exc: Exception) -> HTTPException:
    return HTTPException(404 if isinstance(exc, LookupError) else 409, str(exc))


@router.post("/preview", response_model=ImportPreview)
async def preview_source(
    payload: ImportDraft,
    db: Session,
    authorization: Auth = None,
) -> ImportPreview:
    owner = await personal_owner(db, authorization, "read")
    del owner
    try:
        return imports.preview(payload)
    except imports.ImportError as exc:
        raise _error(exc) from exc


@router.post("", status_code=201, response_model=ImportCommitResult)
async def commit_source(
    payload: ImportCommit,
    db: Session,
    idempotency_key: Annotated[UUID, Header()],
    authorization: Auth = None,
) -> ImportCommitResult:
    owner = await personal_owner(db, authorization, "write")
    try:
        batch, saved, duplicates, proposal_ids = await imports.commit_source(
            db, owner, str(idempotency_key), payload
        )
        await db.commit()
    except imports.ImportError as exc:
        raise _error(exc) from exc
    return ImportCommitResult(
        batch=batch,
        saved_messages=saved,
        duplicate_messages=duplicates,
        proposals_created=len(proposal_ids),
        proposal_ids=proposal_ids,
    )


@router.get("", response_model=list[ImportBatchRead])
async def list_sources(db: Session, authorization: Auth = None) -> list[ImportBatchRead]:
    owner = await personal_owner(db, authorization, "read")
    return await imports.list_batches(db, owner)


@router.delete("/{batch_id}", status_code=204)
async def forget_source(
    batch_id: UUID,
    db: Session,
    authorization: Auth = None,
    revision: Annotated[int, Query(ge=1)] = 1,
) -> None:
    owner = await personal_owner(db, authorization, "delete")
    del revision
    try:
        await imports.forget_batch(db, owner, str(batch_id))
        await db.commit()
    except (LookupError, imports.ImportError) as exc:
        raise _error(exc) from exc
