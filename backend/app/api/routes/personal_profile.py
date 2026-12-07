"""S2 personal profile, specification and controlled context endpoints."""

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.personal_records import PrivateJSONResponse, personal_owner
from app.core.database import get_session
from app.schemas.personal_profile import (
    ClaimDecision,
    ClaimDraft,
    ClaimRead,
    ClaimUseUpdate,
    ContextRead,
    SpecRead,
)
from app.services import personal_profile as profile

router = APIRouter(prefix="/personal/profile", default_response_class=PrivateJSONResponse)
Session = Annotated[AsyncSession, Depends(get_session)]
Auth = Annotated[str | None, Header()]


def _error(exc: Exception) -> HTTPException:
    return HTTPException(404 if isinstance(exc, LookupError) else 409, str(exc))


@router.get("/claims", response_model=list[ClaimRead])
async def list_claims(
    db: Session,
    authorization: Auth = None,
    valid_at: date | None = None,
    known_at: datetime | None = None,
) -> list[ClaimRead]:
    owner = await personal_owner(db, authorization, "read")
    effective_valid_at = valid_at
    if effective_valid_at is None:
        from app.services import personal_calendar as calendar
        effective_valid_at = (await calendar.load(db, owner)).today(datetime.now(UTC))
    return await profile.list_claims(
        db, owner, effective_valid_at, known_at, strict_history=valid_at is not None
    )


@router.post("/claims", status_code=201, response_model=ClaimRead)
async def create_claim(
    payload: ClaimDraft,
    db: Session,
    idempotency_key: Annotated[UUID, Header()],
    authorization: Auth = None,
) -> ClaimRead:
    owner = await personal_owner(db, authorization, "write")
    try:
        claim = await profile.create_claim(
            db, owner, payload, request_key=str(idempotency_key)
        )
        await db.commit()
    except profile.ClaimError as exc:
        raise _error(exc) from exc
    return claim


@router.get("/claims/{claim_id}", response_model=ClaimRead)
async def read_claim(
    claim_id: UUID,
    db: Session,
    authorization: Auth = None,
    revision: Annotated[int | None, Query(ge=1)] = None,
) -> ClaimRead:
    owner = await personal_owner(db, authorization, "read")
    try:
        return await profile.read_claim(db, owner, str(claim_id), revision)
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/claims/{claim_id}/decision", response_model=ClaimRead)
async def decide_claim(
    claim_id: UUID,
    payload: ClaimDecision,
    db: Session,
    authorization: Auth = None,
) -> ClaimRead:
    owner = await personal_owner(db, authorization, "write")
    try:
        claim = await profile.decide_claim(
            db, owner, str(claim_id), payload.revision, payload.decision, payload.entity_revision,
        )
        await db.commit()
    except (LookupError, profile.ClaimError) as exc:
        raise _error(exc) from exc
    return claim


@router.patch("/claims/{claim_id}/use", response_model=ClaimRead)
async def update_claim_use(
    claim_id: UUID,
    payload: ClaimUseUpdate,
    db: Session,
    authorization: Auth = None,
) -> ClaimRead:
    owner = await personal_owner(db, authorization, "write")
    fields = payload.model_fields_set
    try:
        claim = await profile.update_claim_use(
            db, owner, str(claim_id),
            payload.entity_revision or payload.revision,
            privacy_scope=payload.privacy_scope,
            allowed_purposes=payload.allowed_purposes,
            privacy_scope_set="privacy_scope" in fields,
            allowed_purposes_set="allowed_purposes" in fields,
        )
        await db.commit()
    except profile.ClaimError as exc:
        raise _error(exc) from exc
    except LookupError as exc:
        raise _error(exc) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return claim


@router.delete("/claims/{claim_id}", status_code=204)
async def forget_claim(
    claim_id: UUID,
    revision: Annotated[int, Query(ge=1)],
    db: Session,
    authorization: Auth = None,
    entity_revision: Annotated[int | None, Query(ge=1)] = None,
) -> None:
    owner = await personal_owner(db, authorization, "delete")
    try:
        await profile.forget_claim(
            db, owner, str(claim_id), revision, entity_revision=entity_revision,
        )
        await db.commit()
    except (LookupError, profile.ClaimError) as exc:
        raise _error(exc) from exc


@router.get("/spec", response_model=SpecRead)
async def read_spec(db: Session, authorization: Auth = None) -> SpecRead:
    owner = await personal_owner(db, authorization, "read")
    from app.services import personal_calendar as calendar
    today = (await calendar.load(db, owner)).today(datetime.now(UTC))
    return await profile.spec_view(db, owner, today)


@router.get("/context", response_model=ContextRead)
async def read_context(
    db: Session,
    authorization: Auth = None,
    purpose: Annotated[str, Query(pattern="^(self|planning|export)$")] = "self",
    valid_at: date | None = None,
    known_at: datetime | None = None,
    budget_chars: Annotated[int | None, Query(ge=200, le=20_000)] = None,
    cursor: Annotated[str | None, Query(max_length=320)] = None,
) -> ContextRead:
    owner = await personal_owner(db, authorization, "read")
    # B306/Z11：默认“今天”统一用账户业务时钟；显式历史查询启用 strict_history，
    # 不把未知起始的陈述伪装成历史时点的已知事实。
    effective_valid_at = valid_at
    if effective_valid_at is None:
        from app.services import personal_calendar as calendar
        effective_valid_at = (await calendar.load(db, owner)).today(datetime.now(UTC))
    try:
        return await profile.context_view(
            db, owner, purpose, effective_valid_at, known_at, budget_chars, cursor,
            strict_history=valid_at is not None,
        )
    except profile.ClaimError as exc:
        raise _error(exc) from exc
