from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile, status
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import parse_bilibili_export, parse_browser_capture, parse_weibo_export
from app.connectors.github import GitHubImportError, fetch_github_items, normalise_repo_refs
from app.connectors.public_link import PublicLinkCard, build_public_link_items
from app.connectors.registry import list_sources
from app.core.config import get_settings
from app.core.database import get_session
from app.runtime.store import DELETION, StaleInput, read_scope
from app.schemas.evidence import ConnectorImportRead, GitHubImportRead
from app.security import authorize_user
from app.services.connectors import import_connector_items

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/registry")
async def get_source_registry() -> dict:
    """HY4-D: what the Import Hub supports. No credentials, no network."""
    return {"sources": list_sources()}


class PublicLinkImport(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    cards: list[PublicLinkCard] = Field(min_length=1, max_length=50)


@router.post(
    "/public-link/import",
    response_model=ConnectorImportRead,
    status_code=status.HTTP_201_CREATED,
)
async def import_public_links(
    payload: PublicLinkImport,
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
) -> ConnectorImportRead:
    """Store user-pasted link cards. The URL is never fetched."""
    await authorize_user(
        session, user_id=payload.user_id, authorization=authorization, required_scope="write"
    )
    items, skipped = build_public_link_items(payload.cards)
    records, duplicates = await import_connector_items(
        session, user_id=payload.user_id, source_type="public_link", items=items
    )
    return ConnectorImportRead(
        items=records,
        created_count=len(records),
        skipped_count=skipped + duplicates,
        duplicate_count=duplicates,
        connector="public_link_card",
    )


class GitHubImportRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    token: SecretStr = Field(min_length=20, max_length=255)
    repos: list[str] = Field(default_factory=list, max_length=20)
    reviewed_snapshots: dict[str, str] | None = Field(default=None, max_length=10)


@router.post("/github/preview")
async def preview_github(
    payload: GitHubImportRequest,
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
) -> dict:
    await authorize_user(
        session, user_id=payload.user_id, authorization=authorization, required_scope="write",
    )
    diagnostics: list[dict] = []
    try:
        items, _ = await fetch_github_items(
            token=payload.token.get_secret_value(), repos=payload.repos, diagnostics=diagnostics,
        )
    except GitHubImportError as exc:
        raise HTTPException(422, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "连接 GitHub 失败，请稍后重试。") from exc
    return {
        "choices": [{
            "repo": item.metadata["requested_repo"], "name": item.source_name,
            "snapshot": item.metadata["github_snapshot"], "content": item.content,
            "visibility": item.metadata["visibility"],
        } for item in items],
        "diagnostics": diagnostics,
    }


@router.post(
    "/github/import",
    response_model=GitHubImportRead,
    status_code=status.HTTP_201_CREATED,
)
async def import_github(
    payload: GitHubImportRequest,
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
) -> GitHubImportRead:
    """Read repos with the user's own read-only token. The token is not stored."""
    await authorize_user(
        session, user_id=payload.user_id, authorization=authorization, required_scope="write"
    )
    try:
        epoch = await read_scope(session, payload.user_id, DELETION)
        diagnostics: list[dict] = []
        token = payload.token.get_secret_value()
        if payload.reviewed_snapshots is None:
            items, skipped = await fetch_github_items(token=token, repos=payload.repos)
        else:
            refs = normalise_repo_refs(payload.repos)
            if not refs or set(refs) != payload.reviewed_snapshots.keys():
                raise GitHubImportError("请选择已预览的仓库后再导入。")
            items, skipped = await fetch_github_items(
                token=token, repos=refs, diagnostics=diagnostics,
            )
            accepted = []
            for item in items:
                repo = item.metadata["requested_repo"]
                if payload.reviewed_snapshots.get(repo) != item.metadata["github_snapshot"]:
                    diagnostics.append({
                        "repo": repo, "status": "changed", "message": "内容已变更，请重新预览",
                    })
                    skipped += 1
                else:
                    accepted.append(item)
            items = accepted
        stats: dict = {}
        records, duplicates = await import_connector_items(
            session, user_id=payload.user_id, source_type="github", items=items,
            expected_deletion=epoch, stats=stats,
        )
    except StaleInput as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except GitHubImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail="连接 GitHub 失败，请检查网络后重试；令牌未被保存。"
        ) from exc
    return GitHubImportRead(
        items=records,
        created_count=len(records),
        skipped_count=skipped + duplicates,
        duplicate_count=duplicates,
        connector="github_token",
        source_items_created=len(items) - duplicates,
        duplicate_sources=duplicates,
        skipped_sources=skipped,
        diagnostics=diagnostics,
        **stats,
    )


@router.post(
    "/browser/import",
    response_model=ConnectorImportRead,
    status_code=status.HTTP_201_CREATED,
)
async def import_browser_capture(
    session: Session,
    user_id: Annotated[str, Form(min_length=1, max_length=128)],
    upload: Annotated[UploadFile, File()],
    authorization: Annotated[str | None, Header()] = None,
) -> ConnectorImportRead:
    await authorize_user(
        session, user_id=user_id, authorization=authorization, required_scope="write"
    )
    content = await upload.read(2_000_001)
    try:
        items, skipped, platform = parse_browser_capture(content)
        records, duplicates = await import_connector_items(
            session,
            user_id=user_id,
            source_type=f"{platform}_browser",
            items=items,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ConnectorImportRead(
        items=records,
        created_count=len(records),
        skipped_count=skipped,
        duplicate_count=duplicates,
        connector=f"{platform}_browser_capture",
    )


@router.post(
    "/bilibili/import",
    response_model=ConnectorImportRead,
    status_code=status.HTTP_201_CREATED,
)
async def import_bilibili_export(
    session: Session,
    user_id: Annotated[str, Form(min_length=1, max_length=128)],
    upload: Annotated[UploadFile, File()],
    authorization: Annotated[str | None, Header()] = None,
) -> ConnectorImportRead:
    await authorize_user(
        session, user_id=user_id, authorization=authorization, required_scope="write"
    )
    settings = get_settings()
    content = await upload.read(settings.upload_max_bytes + 1)
    if len(content) > settings.upload_max_bytes:
        raise HTTPException(status_code=413, detail="Export file is too large")
    try:
        items, skipped = parse_bilibili_export(content)
        records, duplicates = await import_connector_items(
            session,
            user_id=user_id,
            source_type="bilibili",
            items=items,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ConnectorImportRead(
        items=records,
        created_count=len(records),
        skipped_count=skipped,
        duplicate_count=duplicates,
        connector="bilibili_export",
    )


@router.post(
    "/weibo/import",
    response_model=ConnectorImportRead,
    status_code=status.HTTP_201_CREATED,
)
async def import_weibo_export(
    session: Session,
    user_id: Annotated[str, Form(min_length=1, max_length=128)],
    upload: Annotated[UploadFile, File()],
    authorization: Annotated[str | None, Header()] = None,
) -> ConnectorImportRead:
    """Import a user-provided UTF-8 Weibo JSON or CSV export without platform login."""
    await authorize_user(
        session, user_id=user_id, authorization=authorization, required_scope="write"
    )
    settings = get_settings()
    content = await upload.read(settings.upload_max_bytes + 1)
    if len(content) > settings.upload_max_bytes:
        raise HTTPException(status_code=413, detail="Export file is too large")
    try:
        items, skipped = parse_weibo_export(content, upload.filename)
        records, duplicates = await import_connector_items(
            session,
            user_id=user_id,
            source_type="weibo",
            items=items,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ConnectorImportRead(
        items=records,
        created_count=len(records),
        skipped_count=skipped,
        duplicate_count=duplicates,
        connector="weibo_export",
    )
