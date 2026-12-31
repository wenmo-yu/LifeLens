"""One-click sample workspace endpoints for first-run onboarding."""

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException

from app.api.routes.personal_records import (
    PrivateJSONResponse,
    Session,
    personal_owner,
)
from app.schemas.personal_sample import (
    SampleWorkspaceCleared,
    SampleWorkspaceRead,
)
from app.services import personal_sample as sample

router = APIRouter(
    prefix="/personal/sample-workspace", default_response_class=PrivateJSONResponse
)
Auth = Annotated[str | None, Header()]


@router.get("", response_model=SampleWorkspaceRead)
async def read_sample_workspace(db: Session, authorization: Auth = None) -> dict:
    owner = await personal_owner(db, authorization, "read")
    return await sample.status(db, owner)


@router.post("", response_model=SampleWorkspaceRead)
async def create_sample_workspace(db: Session, authorization: Auth = None) -> dict:
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await sample.load(db, owner)
        await db.commit()
        return result
    except sample.SampleConflict as exc:
        await db.rollback()
        raise HTTPException(409, str(exc)) from exc
    except Exception:
        await db.rollback()
        raise


@router.delete("", response_model=SampleWorkspaceCleared)
async def delete_sample_workspace(db: Session, authorization: Auth = None) -> dict:
    owner = await personal_owner(db, authorization, "delete")
    result = await sample.clear(db, owner)
    await db.commit()
    return result
