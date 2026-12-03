"""Local personal source recall for the assistant and planning workflows."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query

from app.api.routes.personal_records import Auth, PrivateJSONResponse, Session, personal_owner
from app.runtime.agent import personal_tools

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
) -> dict:
    owner = await personal_owner(db, authorization, "read")
    args = {
        "query": query, "purpose": purpose, "offset": offset, "limit": limit,
    }
    if source_types is not None:
        args["source_types"] = list(source_types)
    try:
        return await personal_tools.search_personal_sources(db, owner, args, None)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
