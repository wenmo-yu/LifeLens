"""Local personal source recall for the assistant and planning workflows."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.routes.personal_records import Auth, PrivateJSONResponse, Session, personal_owner
from app.runtime.agent import execution, personal_tools
from app.schemas.agent import PersonalSourceSelection
from app.services import personal_source_review
from app.services.intelligence import context as assistant_context

router = APIRouter(prefix="/personal/sources", default_response_class=PrivateJSONResponse)


@router.get("/search")
async def search(
    db: Session,
    authorization: Auth = None,
    query: str = Query(default="", max_length=200),
    purpose: Annotated[Literal["self", "planning", "export"], Query()] = "self",
    source_types: Annotated[
        list[Literal["record", "claim", "goal", "decision", "career"]] | None, Query()
    ] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    since: date | None = None,
    until: date | None = None,
    ids: Annotated[list[str] | None, Query(max_length=40)] = None,
) -> dict:
    owner = await personal_owner(db, authorization, "read")
    args = {
        "query": query, "purpose": purpose, "offset": offset, "limit": limit,
        "since": since, "until": until, "ids": ids,
    }
    if source_types is not None:
        args["source_types"] = list(source_types)
    try:
        return await personal_tools.search_personal_sources(db, owner, args, None)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/recommend")
async def recommend(
    db: Session,
    authorization: Auth = None,
    query: str = Query(min_length=1, max_length=200),
    purpose: Annotated[Literal["self", "planning"], Query()] = "self",
    limit: Annotated[int, Query(ge=1, le=12)] = 12,
    topic_key: str | None = None,
) -> dict:
    """Locally recall editable source candidates for a user question."""
    owner = await personal_owner(db, authorization, "read")
    try:
        return await assistant_context.recommend(
            db, owner, query=query, purpose=purpose, limit=limit, topic_key=topic_key,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/agent-preview")
async def preview_agent(payload: PersonalSourceSelection, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "write")
    try:
        return await personal_tools.preview_selection(db, owner, payload.model_dump(mode="json"))
    except (LookupError, ValueError, execution.InvalidExecutionSpec) as exc:
        raise HTTPException(409, str(exc)) from exc


class SourceConfirmation(BaseModel):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")
    revision: int = Field(ge=1, strict=True)


@router.get("/pending-review")
async def pending_review(db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    return await personal_source_review.pending_items(db, owner)


@router.post("/pending-review/{kind}/{identifier}", status_code=204)
async def confirm_source(
    kind: Literal["record", "goal", "decision", "career"], identifier: UUID,
    payload: SourceConfirmation, db: Session, authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "write")
    try:
        await personal_source_review.confirm(
            db, owner, kind, str(identifier), payload.token, payload.revision,
        )
        await db.commit()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
