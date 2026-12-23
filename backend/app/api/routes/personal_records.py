import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import JSONResponse

from app.core.config import get_settings
from app.core.database import get_session
from app.runtime.store import check_write_scope
from app.schemas.personal_record import RecordExport, RecordInput, RecordRead, RecordUpdate
from app.security import authorize_user
from app.security.auth import Principal
from app.services import personal_record as records


class PrivateJSONResponse(JSONResponse):
    def __init__(self, content, status_code: int = 200, **kwargs):
        headers = {**(kwargs.pop("headers", None) or {}), "Cache-Control": "no-store"}
        super().__init__(content, status_code=status_code, headers=headers, **kwargs)


router = APIRouter(prefix="/personal/records", default_response_class=PrivateJSONResponse)
Session = Annotated[AsyncSession, Depends(get_session)]
Auth = Annotated[str | None, Header()]


async def personal_principal(db: AsyncSession, authorization: str | None, scope: str) -> Principal:
    settings = get_settings()
    if settings.auth_mode != "required" or not (
        settings.personal_workspace_enabled or settings.desktop_user_id
    ):
        raise HTTPException(404, "个人工作区需要启用账号授权")
    return await authorize_user(
        db, user_id=None, authorization=authorization, required_scope=scope
    )


async def personal_owner(db: AsyncSession, authorization: str | None, scope: str) -> str:
    return (await personal_principal(db, authorization, scope)).user_id


def _record_error(exc: Exception) -> HTTPException:
    return HTTPException(404 if isinstance(exc, LookupError) else 409, str(exc))


@router.get("")
async def list_personal_records(
    db: Session,
    authorization: Auth = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 21,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[RecordRead]:
    owner = await personal_owner(db, authorization, "read")
    return await records.list_records(db, owner, limit, offset)


@router.post("", status_code=201)
async def create_personal_record(
    payload: RecordInput,
    db: Session,
    idempotency_key: Annotated[UUID, Header()],
    authorization: Auth = None,
) -> RecordRead:
    owner = await personal_owner(db, authorization, "write")
    try:
        record = await records.create_record(db, owner, str(idempotency_key), payload)
        await db.commit()
    except (LookupError, records.RecordConflict) as exc:
        raise _record_error(exc) from exc
    return record


@router.post("/export")
async def export_selected_records(
    payload: RecordExport,
    db: Session,
    authorization: Auth = None,
) -> Response:
    owner = await personal_owner(db, authorization, "export")
    await check_write_scope(db, owner)
    exported = []
    try:
        for item in payload.items:
            record = await records.read_record(db, owner, str(item.id))
            if record.revision != item.revision:
                raise records.RecordConflict("记录已更新，请重新预览后导出")
            exported.append(record)
    except (LookupError, records.RecordConflict) as exc:
        raise _record_error(exc) from exc
    if payload.format == "json":
        content = json.dumps(
            {
                "schema_version": 1,
                "records": [record.model_dump(mode="json") for record in exported],
            },
            ensure_ascii=False,
            indent=2,
        )
        media_type = "application/json"
    else:
        content = (
            "# LifeLens 个人记录\n\n"
            + "\n\n".join(
                f"## {record.event_date or '发生日期未填写'}\n\n"
                f"记录 {record.id} · 版本 {record.revision}\n\n"
                + "\n".join(f"    {line}" for line in record.body.split("\n"))
                for record in exported
            )
            + "\n"
        )
        media_type = "text/markdown"
    await db.commit()
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="lifelens-records.{payload.format}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/{record_id}")
async def read_personal_record(
    record_id: UUID,
    db: Session,
    authorization: Auth = None,
    revision: Annotated[int | None, Query(ge=1)] = None,
) -> RecordRead:
    owner = await personal_owner(db, authorization, "read")
    try:
        return await records.read_record(db, owner, str(record_id), revision)
    except LookupError as exc:
        raise _record_error(exc) from exc


@router.put("/{record_id}")
async def edit_personal_record(
    record_id: UUID,
    payload: RecordUpdate,
    db: Session,
    authorization: Auth = None,
) -> RecordRead:
    owner = await personal_owner(db, authorization, "write")
    try:
        record = await records.edit_record(db, owner, str(record_id), payload)
        await db.commit()
    except (LookupError, records.RecordConflict) as exc:
        raise _record_error(exc) from exc
    return record


@router.delete("/{record_id}", status_code=204, response_class=Response)
async def delete_personal_record(
    record_id: UUID,
    revision: Annotated[int, Query(ge=1)],
    db: Session,
    authorization: Auth = None,
) -> Response:
    owner = await personal_owner(db, authorization, "delete")
    try:
        await records.forget_record(db, owner, str(record_id), revision)
        await db.commit()
    except (LookupError, records.RecordConflict) as exc:
        raise _record_error(exc) from exc
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
