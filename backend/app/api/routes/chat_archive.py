"""Signed-in access to archives, durable analysis and reviewable observations."""

import asyncio
import io
from datetime import date
from pathlib import PurePath
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import TypeAdapter, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException

from app.api.routes.personal_records import (
    Auth,
    PrivateJSONResponse,
    Session,
    personal_owner,
    personal_principal,
)
from app.ingestion.conversations import archive
from app.schemas.chat_archive import (
    AnalysisConfirm,
    AnalysisJobConfirm,
    AnalysisJobSelection,
    AnalysisSelection,
    ArchiveConfirm,
    ArchiveSelection,
    ChatWindow,
    IdentityConfirm,
    ImportCommit,
    ImportSelection,
    InsightDecision,
    InsightProjection,
    Name,
    Zone,
)
from app.services import chat_analysis as analysis
from app.services import chat_archive as chats
from app.services import chat_insight_synthesis as synthesis
from app.services import intelligence_assistant as assistant
from app.services import intelligence_interview as interview
from app.services import intelligence_topics as topics
from app.services.intelligence import legacy_adapter
from app.services.personal_decision_model import DecisionTaskConflict
from app.services.personal_profile import ClaimError

router = APIRouter(prefix="/personal", default_response_class=PrivateJSONResponse)
Offset = Annotated[int, Query(ge=0, le=120_000)]
Limit = Annotated[int, Query(ge=1, le=100)]
Search = Annotated[str, Query(max_length=150)]


def _error(exc: Exception) -> HTTPException:
    from app.api.errors import api_error

    return api_error(exc)


@router.post("/conversations/ocr/scan")
async def scan_screenshot(request: Request, db: Session, authorization: Auth = None):
    """Screenshot OCR is optional; without a local engine no image is stored or sent."""
    import importlib.util

    await personal_owner(db, authorization, "write")
    available = any(
        importlib.util.find_spec(name) is not None
        for name in ("paddleocr", "winrt")
    )
    if not available:
        raise HTTPException(503, "未安装可用的本地 OCR 依赖；截图不会上传或保存。")
    raise HTTPException(501, "本地 OCR 已检测到依赖，但尚未完成安全校对流程。")


@router.post("/conversations/scan")
async def scan(request: Request, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "write")
    limit = archive.MAX_BYTES + 1024 * 1024  # Bound multipart framing as well as the archive.
    size = 0

    async def receive():
        nonlocal size
        message = await request.receive()
        size += len(message.get("body", b""))
        if size > limit:
            raise MultiPartException("选定资料总量超过单次导入上限")
        return message

    bounded = Request(request.scope, receive)
    try:
        async with bounded.form(
            max_files=archive.MAX_ENTRIES, max_fields=8, max_part_size=300_000
        ) as form:
            account = TypeAdapter(Name).validate_python(form.get("account"))
            zone = TypeAdapter(Zone).validate_python(form.get("time_zone"))
            pasted, title = form.get("pasted", ""), form.get("title", "")
            if (
                not isinstance(pasted, str)
                or not isinstance(title, str)
                or (len(pasted) > 65_000 or len(title) > 200)
            ):
                raise HTTPException(422, "粘贴文本或会话名超过单次上限")
            uploads = [value for value in form.getlist("files") if isinstance(value, UploadFile)]
            if not uploads and not pasted.strip():
                raise HTTPException(422, "请选择聊天文件或粘贴聊天文字")
            if sum(file.size or 0 for file in uploads) > archive.MAX_BYTES:
                raise HTTPException(413, "所选文件总量超过 48 MiB")
            inputs = []
            for file in uploads:
                name = PurePath((file.filename or "未命名").replace(chr(92), "/")).name[:200]
                inputs.append((name, file.file))
            if pasted.strip():
                inputs.append(("手动粘贴.txt", io.BytesIO(pasted.encode())))
            result = await run_in_threadpool(chats.create_scan, owner, account, zone, inputs, title)
        asyncio.get_running_loop().call_later(
            chats.SCAN_TTL.total_seconds(),
            chats.discard_scan,
            owner,
            result["id"],
        )
        return result
    except (HTTPException, MultiPartException) as exc:
        if size > limit:
            raise HTTPException(413, "选定资料总量超过单次导入上限") from exc
        raise
    except ValidationError as exc:
        raise HTTPException(422, "请填写本地账号标签和有效来源时区") from exc
    except chats.ScanQuotaError as exc:
        raise HTTPException(429, str(exc)) from exc
    except archive.ArchiveError as exc:
        raise _error(exc) from exc


@router.post("/conversations/import-jobs", status_code=201)
async def create_import_job(request: Request, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "write")
    limit = archive.MAX_BYTES + 1024 * 1024
    size = 0

    async def receive():
        nonlocal size
        message = await request.receive()
        size += len(message.get("body", b""))
        if size > limit:
            raise MultiPartException("选定资料总量超过单次导入上限")
        return message

    bounded = Request(request.scope, receive)
    try:
        async with bounded.form(
            max_files=archive.MAX_ENTRIES, max_fields=8, max_part_size=300_000
        ) as form:
            account = TypeAdapter(Name).validate_python(form.get("account"))
            zone = TypeAdapter(Zone).validate_python(form.get("time_zone"))
            key = TypeAdapter(UUID).validate_python(form.get("request_key"))
            pasted, title = form.get("pasted", ""), form.get("title", "")
            if not isinstance(pasted, str) or not isinstance(title, str) or len(pasted) > 65_000:
                raise HTTPException(422, "粘贴文本或会话名超过单次上限")
            uploads = [value for value in form.getlist("files") if isinstance(value, UploadFile)]
            if not uploads and not pasted.strip():
                raise HTTPException(422, "请选择聊天文件或粘贴聊天文字")
            if sum(file.size or 0 for file in uploads) > archive.MAX_BYTES:
                raise HTTPException(413, "所选文件总量超过 48 MiB")
            inputs = []
            for file in uploads:
                name = PurePath((file.filename or "未命名").replace(chr(92), "/")).name[:200]
                inputs.append((name, file.file))
            if pasted.strip():
                inputs.append(("手动粘贴.txt", io.BytesIO(pasted.encode())))
            return await chats.create_import_job(db, owner, account, zone, str(key), inputs, title)
    except (HTTPException, MultiPartException) as exc:
        if size > limit:
            raise HTTPException(413, "选定资料总量超过单次导入上限") from exc
        raise
    except ValidationError as exc:
        raise HTTPException(422, "请填写账号标签、有效时区和请求标识") from exc
    except archive.ArchiveError as exc:
        raise _error(exc) from exc


@router.get("/conversations/import-jobs")
async def list_import_jobs(
    db: Session, authorization: Auth = None, offset: Offset = 0, limit: Limit = 20
):
    owner = await personal_owner(db, authorization, "read")
    return await chats.job_page(db, owner, offset, limit)


@router.get("/conversations/import-jobs/{identifier}")
async def get_import_job(identifier: UUID, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        return chats.job_view(await chats.owned_job(db, owner, str(identifier)))
    except LookupError as exc:
        raise _error(exc) from exc


@router.get("/conversations/import-jobs/{identifier}/items")
async def get_import_job_items(
    identifier: UUID,
    db: Session,
    authorization: Auth = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await chats.staged_page(db, owner, str(identifier), offset, limit)
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/conversations/import-jobs/{identifier}/cancel")
async def cancel_import_job(
    identifier: UUID,
    db: Session,
    authorization: Auth = None,
    revision: Annotated[int, Query(ge=1)] = 1,
):
    owner = await personal_owner(db, authorization, "write")
    try:
        return await chats.cancel_import_job(db, owner, str(identifier), revision)
    except (LookupError, archive.ArchiveError) as exc:
        raise _error(exc) from exc


@router.post("/conversations/import-jobs/{identifier}/preview")
async def preview_import_job(
    identifier: UUID, payload: ImportSelection, db: Session, authorization: Auth = None
):
    owner = await personal_owner(db, authorization, "write")
    try:
        return await chats.preview_import_selection(
            db, owner, str(identifier), payload.model_dump(mode="json")
        )
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/conversations/import-jobs/{identifier}/commit", status_code=201)
async def commit_import_job(
    identifier: UUID, payload: ImportCommit, db: Session, authorization: Auth = None
):
    owner = await personal_owner(db, authorization, "write")
    try:
        return await chats.commit_import_selection(
            db, owner, str(identifier), payload.fingerprint, str(payload.request_key)
        )
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/conversations/import-jobs/{identifier}/resume")
async def resume_import_job(
    identifier: UUID,
    db: Session,
    authorization: Auth = None,
    revision: Annotated[int, Query(ge=1)] = 1,
):
    owner = await personal_owner(db, authorization, "write")
    try:
        job = await chats.owned_job(db, owner, str(identifier))
        if job.revision != revision:
            raise archive.ArchiveError("导入任务已变化，请刷新后重试")
        if job.status not in ("paused", "failed"):
            raise archive.ArchiveError("只有暂停或失败的任务可以恢复")
        job.status, job.revision = "ready_for_review", job.revision + 1
        await db.flush()
        return chats.job_view(job)
    except (LookupError, archive.ArchiveError) as exc:
        raise _error(exc) from exc


@router.post("/conversations/{identifier}/identity/confirm")
async def confirm_identity(
    identifier: UUID, payload: IdentityConfirm, db: Session, authorization: Auth = None
):
    owner = await personal_owner(db, authorization, "write")
    try:
        return await chats.confirm_participant_binding(
            db, owner, str(identifier), payload.raw_sender,
            payload.confirmed_as, payload.reason,
        )
    except LookupError as exc:
        raise _error(exc) from exc


@router.get("/conversations/scans/{identifier}/sessions")
async def get_scan_sessions(
    identifier: UUID,
    db: Session,
    authorization: Auth = None,
    q: Search = "",
    offset: Offset = 0,
    limit: Limit = 20,
    kind: Literal["", "direct", "group", "unknown"] = "",
):
    owner = await personal_owner(db, authorization, "read")
    try:
        return chats.scan_sessions(chats.owned_scan(owner, str(identifier)), q, offset, limit, kind)
    except LookupError as exc:
        raise _error(exc) from exc


@router.delete("/conversations/scans/{identifier}", status_code=204)
async def discard_scan(identifier: UUID, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "write")
    chats.discard_scan(owner, str(identifier))


@router.post("/conversations/preview")
async def import_preview(payload: ArchiveSelection, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        result, _, _ = await chats.preview(db, owner, payload)
        return result
    except (archive.ArchiveError, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/conversations/imports", status_code=201)
async def import_archive(payload: ArchiveConfirm, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "write")
    try:
        return await chats.commit(db, owner, payload)
    except (archive.ArchiveError, LookupError) as exc:
        raise _error(exc) from exc


@router.get("/conversations/imports")
async def list_batches(
    db: Session, authorization: Auth = None, offset: Offset = 0, limit: Limit = 20
):
    return await chats.batches(db, await personal_owner(db, authorization, "read"), offset, limit)


@router.get("/conversations/imports/{identifier}/withdrawal")
async def withdrawal(identifier: UUID, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await chats.revoke_batch(db, owner, str(identifier), apply=False)
    except LookupError as exc:
        raise _error(exc) from exc


@router.delete("/conversations/imports/{identifier}")
async def withdraw_batch(identifier: UUID, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "delete")
    try:
        return await chats.revoke_batch(db, owner, str(identifier), apply=True)
    except LookupError as exc:
        raise _error(exc) from exc


@router.get("/conversations")
async def list_sessions(
    db: Session,
    authorization: Auth = None,
    q: Search = "",
    offset: Offset = 0,
    limit: Limit = 25,
):
    owner = await personal_owner(db, authorization, "read")
    return await chats.session_page(db, owner, offset, limit, q)


@router.get("/conversations/{session_id}/messages")
async def list_messages(
    session_id: UUID,
    db: Session,
    authorization: Auth = None,
    q: Search = "",
    offset: Offset = 0,
    limit: Limit = 30,
    kind: Annotated[str, Query(max_length=16)] = "",
    only_self: bool = False,
    cursor: Annotated[str, Query(max_length=100)] = "",
    include_undated: bool = True,
    time_zone: Zone = "Asia/Shanghai",
    since: date | None = None,
    until: date | None = None,
):
    owner = await personal_owner(db, authorization, "read")
    try:
        session = await chats.owned_session(db, owner, str(session_id))
        window = ChatWindow(since=since, until=until, include_undated=include_undated)
        return await chats.message_page(
            db,
            session,
            window,
            time_zone,
            offset=offset,
            limit=limit,
            query=q,
            kind=kind,
            only_self=only_self,
            cursor=cursor,
        )
    except (ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.get("/conversations/{session_id}/messages/{message_id}")
async def read_message(
    session_id: UUID,
    message_id: UUID,
    db: Session,
    authorization: Auth = None,
):
    from sqlalchemy import select

    from app.models.chat_archive import ChatArchiveBatch, ChatArchiveLink, ChatArchiveMessage

    owner = await personal_owner(db, authorization, "read")
    try:
        session = await chats.owned_session(db, owner, str(session_id))
        row = await db.get(ChatArchiveMessage, str(message_id))
        if row is None or row.session_id != session.id or row.forgotten:
            raise LookupError("找不到该消息")
        sources = await db.execute(
            select(
                ChatArchiveLink.batch_id,
                ChatArchiveLink.locator,
                ChatArchiveBatch.created_at,
            )
            .join(ChatArchiveBatch, ChatArchiveBatch.id == ChatArchiveLink.batch_id)
            .where(ChatArchiveLink.message_id == row.id)
            .order_by(ChatArchiveBatch.created_at.desc())
            .limit(50)
        )
        return {
            **chats.message_view(row, session),
            "sources": [dict(item._mapping) for item in sources],
        }
    except LookupError as exc:
        raise _error(exc) from exc


@router.delete("/conversations/{session_id}/messages/{message_id}", status_code=204)
async def forget_message(
    session_id: UUID,
    message_id: UUID,
    db: Session,
    authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "delete")
    try:
        await chats.forget_message(db, owner, str(session_id), str(message_id))
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/analysis/preview")
async def analysis_preview(payload: AnalysisSelection, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    try:
        return await legacy_adapter.preview(db, actor.user_id, payload, actor.token_id)
    except (archive.ArchiveError, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/analysis/jobs/preview")
async def analysis_job_preview(
    payload: AnalysisJobSelection, db: Session, authorization: Auth = None
):
    actor = await personal_principal(db, authorization, "manage")
    try:
        return await legacy_adapter.job_preview(db, actor.user_id, payload, actor.token_id)
    except (archive.ArchiveError, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/analysis/jobs", status_code=201)
async def start_analysis_job(payload: AnalysisJobConfirm, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    try:
        result = await legacy_adapter.authorize_job(db, actor, payload)
        await db.commit()
        return result
    except (archive.ArchiveError, LookupError, DecisionTaskConflict) as exc:
        raise _error(exc) from exc


@router.get("/analysis/jobs")
async def list_analysis_jobs(
    db: Session, authorization: Auth = None, offset: Offset = 0, limit: Limit = 20
):
    owner = await personal_owner(db, authorization, "read")
    return await legacy_adapter.job_page(db, owner, offset, limit)


@router.get("/analysis/jobs/{identifier}")
async def read_analysis_job(identifier: UUID, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await legacy_adapter.job_view(db, owner, str(identifier))
    except LookupError as exc:
        raise _error(exc) from exc


@router.get("/analysis/jobs/{identifier}/sessions")
async def read_analysis_job_sessions(identifier: UUID, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        await legacy_adapter.owned_job(db, owner, str(identifier))
        return {"items": await legacy_adapter.job_sessions(db, owner, str(identifier))}
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/analysis/jobs/{identifier}/{action}")
async def control_analysis_job(
    identifier: UUID,
    action: Literal["pause", "resume", "cancel", "retry"],
    db: Session,
    authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    try:
        result = await legacy_adapter.control_job(db, actor, str(identifier), action)
        await db.commit()
        return result
    except (archive.ArchiveError, LookupError) as exc:
        raise _error(exc) from exc


@router.get("/analysis/coverage")
async def analysis_coverage(
    db: Session,
    authorization: Auth = None,
    offset: Offset = 0,
    limit: Limit = 50,
    status: Search = "",
):
    owner = await personal_owner(db, authorization, "read")
    return await legacy_adapter.coverage_page(db, owner, offset, limit, status)


@router.get("/analysis/run-insights")
async def analysis_run_insights(
    db: Session, authorization: Auth = None, offset: Offset = 0, limit: Limit = 50
):
    owner = await personal_owner(db, authorization, "read")
    return await legacy_adapter.run_insights_page(db, owner, offset, limit)


@router.post("/analysis/runs", status_code=201)
async def start_analysis(payload: AnalysisConfirm, db: Session, authorization: Auth = None):
    actor = await personal_principal(db, authorization, "manage")
    try:
        result = await legacy_adapter.authorize(db, actor, payload)
        await db.commit()
        return result
    except (archive.ArchiveError, LookupError, DecisionTaskConflict) as exc:
        raise _error(exc) from exc


@router.get("/analysis/runs")
async def list_analysis(
    db: Session,
    authorization: Auth = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    owner = await personal_owner(db, authorization, "read")
    return await legacy_adapter.run_page(db, owner, offset, limit)


@router.get("/analysis/runs/{identifier}")
async def read_analysis(identifier: UUID, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await legacy_adapter.run_view(db, owner, str(identifier))
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/analysis/runs/{identifier}/{action}")
async def control_analysis(
    identifier: UUID,
    action: Literal["pause", "resume", "cancel", "retry"],
    db: Session,
    authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "manage")
    try:
        result = await legacy_adapter.control(db, actor, str(identifier), action)
        await db.commit()
        return result
    except (archive.ArchiveError, LookupError, DecisionTaskConflict) as exc:
        raise _error(exc) from exc


@router.get("/model-capabilities")
async def model_capabilities(db: Session, authorization: Auth = None):
    from app.evaluation import chat_insight_eval as evaluation

    await personal_owner(db, authorization, "read")
    try:
        target = analysis._target().model_dump(mode="json")
        available = True
    except archive.ArchiveError:
        target, available = None, False
    return evaluation.capability(available, target)


@router.get("/insights/overview")
async def insights_overview(db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    return await legacy_adapter.insight_overview(db, owner)


@router.get("/evidence/resolve")
async def resolve_evidence(ref: Search, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    from app.services import evidence_registry

    try:
        return await evidence_registry.resolve(db, owner, ref)
    except LookupError as exc:
        raise _error(exc) from exc


@router.get("/inbox")
async def personal_inbox_page(
    db: Session, authorization: Auth = None, offset: Offset = 0, limit: Limit = 20
):
    owner = await personal_owner(db, authorization, "read")
    from app.services import personal_inbox

    return await personal_inbox.page(db, owner, offset, limit)


@router.get("/inbox/counts")
async def personal_inbox_counts(db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    from app.services import personal_inbox

    return await personal_inbox.counts(db, owner)


@router.post("/assistant/balanced-context")
async def assistant_balanced_context(payload: dict, db: Session, authorization: Auth = None):
    """J4：已选陈述的去重平衡视图（反例与支持分离，用途经统一 Gate 校验）。

    payload: {"claim_ids": [...], "purpose": "self"|"planning"|"export"}
    """
    owner = await personal_owner(db, authorization, "read")
    claim_ids = payload.get("claim_ids") if isinstance(payload, dict) else None
    if not isinstance(claim_ids, list) or len(claim_ids) > 50 or any(
        not isinstance(item, str) for item in claim_ids
    ):
        raise HTTPException(422, "陈述标识无效")
    purpose = payload.get("purpose") if isinstance(payload, dict) else "self"
    if purpose not in ("self", "planning", "export"):
        raise HTTPException(422, "用途无效")
    return await assistant.balanced_context(db, owner, claim_ids=claim_ids, purpose=purpose)


@router.get("/insights/interview-candidates")
async def insights_interview_candidates(
    db: Session,
    authorization: Auth = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """J3：由未解决认知驱动的确定性追问候选（非随机、非语义综合）。"""
    owner = await personal_owner(db, authorization, "read")
    return await interview.question_candidates(db, owner, offset=offset, limit=limit)


@router.get("/insights/topic-timeline")
async def insights_topic_timeline(
    db: Session,
    authorization: Auth = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """J2：按主题聚合的权威陈述时间线（确定性本地聚合，非语义综合）。"""
    owner = await personal_owner(db, authorization, "read")
    return await topics.topic_timeline(db, owner, offset=offset, limit=limit)


@router.get("/insights/synthesis")
async def list_synthesis(
    db: Session, authorization: Auth = None, offset: Offset = 0, limit: Limit = 20
):
    owner = await personal_owner(db, authorization, "read")
    return await synthesis.synthesize_page(db, owner, offset, limit)


@router.post("/insights/topics/{topic_key}/synthesize")
async def synthesize_topic(topic_key: str, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await synthesis.synthesize_topic(db, owner, topic_key)
        await db.commit()
        return result
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/insights")
async def list_insights(
    db: Session,
    authorization: Auth = None,
    offset: Offset = 0,
    limit: Limit = 20,
    status: Literal["", "needs_review", "confirmed", "rejected", "withdrawn"] = "",
):
    owner = await personal_owner(db, authorization, "read")
    return await legacy_adapter.insight_page(db, owner, status, offset, limit)


@router.get("/insights/{identifier}/evidence")
async def read_insight_evidence(
    identifier: UUID,
    db: Session,
    authorization: Auth = None,
    offset: Offset = 0,
    limit: Limit = 25,
):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await legacy_adapter.evidence(db, owner, str(identifier), offset, limit)
    except LookupError as exc:
        raise _error(exc) from exc


@router.get("/insights/{identifier}/related")
async def read_related_insights(identifier: UUID, db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    try:
        return await legacy_adapter.related(db, owner, str(identifier))
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/insights/{identifier}/decision")
async def decide_insight(
    identifier: UUID,
    payload: InsightDecision,
    db: Session,
    authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await legacy_adapter.decide(db, owner, str(identifier), payload)
        await db.commit()
        return result
    except (archive.ArchiveError, LookupError, ClaimError) as exc:
        raise _error(exc) from exc


@router.post("/insights/{identifier}/projection")
async def project_insight(
    identifier: UUID,
    payload: InsightProjection,
    db: Session,
    authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "write")
    try:
        result = await legacy_adapter.project(db, actor, str(identifier), payload)
        await db.commit()
        return result
    except (ValueError, LookupError) as exc:
        raise _error(exc) from exc
