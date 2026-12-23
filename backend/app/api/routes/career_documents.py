from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.llm.provider import get_llm_provider
from app.models.career_documents import CareerDocumentVersion, CareerDossier
from app.runtime.store import StaleInput
from app.schemas.career_documents import DocumentInput, DocumentWrite, DossierWrite
from app.security import authorize_user
from app.services.career_documents import (
    CareerConflict,
    document_view,
    dossier_view,
    draft_document,
    draft_from_source,
    forget_document,
    render_document,
    save_document,
    write_dossier,
)
from app.services.personal_source_review import pending_ids

router = APIRouter(prefix="/career")
Session = Annotated[AsyncSession, Depends(get_session)]
Auth = Annotated[str | None, Header()]


@router.get("/{user_id}/dossier")
async def get_dossier(user_id: str, db: Session, authorization: Auth = None) -> dict:
    await authorize_user(db, user_id=user_id, authorization=authorization, required_scope="read")
    return dossier_view(await db.get(CareerDossier, user_id))


@router.put("/{user_id}/dossier")
async def put_dossier(
    user_id: str, payload: DossierWrite, db: Session, authorization: Auth = None,
) -> dict:
    principal = await authorize_user(
        db, user_id=user_id, authorization=authorization, required_scope="write", touch=False,
    )
    try:
        row = await write_dossier(db, principal, payload)
        await db.commit()
    except (CareerConflict, StaleInput) as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return dossier_view(row)


@router.get("/{user_id}/dossier/source-draft/{evidence_id}")
async def get_source_draft(
    user_id: str, evidence_id: UUID, db: Session, authorization: Auth = None,
) -> dict:
    await authorize_user(db, user_id=user_id, authorization=authorization, required_scope="read")
    try:
        draft = await draft_from_source(db, user_id, str(evidence_id))
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return draft.model_dump(mode="json")


@router.post("/{user_id}/documents/draft")
async def create_draft(
    user_id: str, payload: DocumentInput, db: Session, authorization: Auth = None,
) -> dict:
    await authorize_user(
        db, user_id=user_id, authorization=authorization,
        required_scope="write" if payload.polish else "read",
    )
    try:
        provider = get_llm_provider() if payload.polish else None
        return await draft_document(db, user_id, payload, provider)
    except CareerConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/{user_id}/documents", status_code=201)
async def create_document(
    user_id: str, payload: DocumentWrite, db: Session, authorization: Auth = None,
) -> dict:
    await authorize_user(
        db, user_id=user_id, authorization=authorization, required_scope="write", touch=False,
    )
    try:
        row = await save_document(db, user_id, payload)
        await db.commit()
    except (CareerConflict, StaleInput) as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return document_view(row)


@router.get("/{user_id}/documents")
async def list_documents(
    user_id: str, db: Session, limit: int = 30, offset: int = 0, authorization: Auth = None,
) -> list[dict]:
    await authorize_user(db, user_id=user_id, authorization=authorization, required_scope="read")
    rows = await db.scalars(select(CareerDocumentVersion).where(
        CareerDocumentVersion.user_id == user_id,
    ).order_by(CareerDocumentVersion.created_at.desc(), CareerDocumentVersion.id.desc())
        .limit(min(50, max(1, limit))).offset(max(0, offset)))
    return [document_view(row) for row in rows]


@router.get("/{user_id}/documents/{version_id}/download")
async def download_document(
    user_id: str, version_id: UUID, db: Session,
    format: Literal["md", "docx"] = "md", authorization: Auth = None,
) -> Response:
    await authorize_user(db, user_id=user_id, authorization=authorization, required_scope="read")
    row = await db.get(CareerDocumentVersion, str(version_id))
    if row is None or row.user_id != user_id:
        raise HTTPException(404, "Document version not found")
    if (await pending_ids(db, user_id)).get("career", set()).intersection(
        row.input_snapshot.get("entry_ids", []),
    ):
        raise HTTPException(409, "文档包含待复核的职业来源，请复核后再下载")
    is_docx = format == "docx"
    media_type = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if is_docx else "text/markdown; charset=utf-8"
    )
    filename = f"careerlens-{row.kind}-v{row.version}.{format}"
    return Response(
        render_document(row.content, docx=is_docx), media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"',
                 "Cache-Control": "no-store"},
    )


@router.delete("/{user_id}/documents/{document_id}", status_code=204)
async def delete_document(
    user_id: str, document_id: UUID, db: Session, authorization: Auth = None,
) -> Response:
    await authorize_user(
        db, user_id=user_id, authorization=authorization, required_scope="write", touch=False,
    )
    await forget_document(db, user_id, str(document_id))
    await db.commit()
    return Response(status_code=204)
