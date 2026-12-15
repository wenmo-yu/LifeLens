"""Scope previews, source attribution and revocation for local archives."""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from datetime import date as date_cls
from threading import Lock
from typing import BinaryIO
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.conversations import archive
from app.models.chat_archive import ChatArchiveBatch as Batch
from app.models.chat_archive import ChatArchiveLink as Link
from app.models.chat_archive import ChatArchiveMessage as Message
from app.models.chat_archive import ChatArchiveSession as Conversation
from app.models.chat_archive import ChatImportJob as ImportJob
from app.models.chat_archive import ChatImportStagedMessage as StagedMessage
from app.models.chat_archive import ChatParticipantBinding as Binding
from app.models.chat_archive import ChatSourceAccount as SourceAccount
from app.runtime.store import check_write_scope
from app.schemas.chat_archive import ArchiveConfirm, ArchiveSelection, ChatWindow

SCAN_TTL = timedelta(minutes=10)
SCAN_LIMIT_PER_OWNER = 2
SCAN_LIMIT_TOTAL = 8
SCANS: dict[str, "Scan"] = {}
SCAN_LOCK = Lock()


class ScanQuotaError(archive.ArchiveError):
    """The bounded in-memory preview pool is full; never evict another owner's work."""


@dataclass(slots=True)
class Scan:
    owner: str
    account: str
    zone: ZoneInfo
    files: list[str]
    warnings: list[dict]
    sessions: dict[str, archive.Conversation]
    expires: datetime


def utc(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


def chunks(items: list, size: int = 400):
    for index in range(0, len(items), size):
        yield items[index : index + size]


def clean_scans() -> None:
    # Called under SCAN_LOCK.
    now = datetime.now(UTC)
    for key in [key for key, value in SCANS.items() if value.expires <= now]:
        del SCANS[key]


def create_scan(
    owner: str,
    account: str,
    zone: str,
    inputs: list[tuple[str, BinaryIO]],
    title: str,
) -> dict:
    sessions: dict[str, archive.Conversation] = {}
    names = []
    warnings = []
    total_bytes = total_messages = text_bytes = 0
    for filename, data in inputs:
        try:
            total_bytes += archive.size_and_hash(data)[0]
            if total_bytes > archive.MAX_BYTES:
                raise archive.ArchiveError("全部文件体积超过单次导入上限")
            parsed = archive.parse(filename, data, ZoneInfo(zone), title)
            text_bytes += sum(len(row.text.encode()) for item in parsed for row in item.messages)
            if text_bytes > archive.MAX_BYTES:
                raise archive.ArchiveError("解析后正文总量超过单次导入上限")
            total_messages += sum(len(item.messages) for item in parsed)
            if total_messages > archive.MAX_MESSAGES:
                raise archive.ArchiveError("全部文件消息数超过单次导入上限")
            names.append(filename)
            for item in parsed:
                if not item.messages:
                    continue
                existing = sessions.get(item.key)
                if existing:
                    existing.participants.update(item.participants)
                    existing.messages.extend(item.messages)
                else:
                    sessions[item.key] = item
        except archive.ArchiveError as exc:
            warnings.append({"file": filename, "reason": str(exc)})
    if not sessions:
        raise archive.ArchiveError(warnings[0]["reason"] if warnings else "未找到可以导入的聊天")
    identifier = str(uuid4())
    expires = datetime.now(UTC) + SCAN_TTL
    with SCAN_LOCK:
        clean_scans()
        owned = [key for key, value in SCANS.items() if value.owner == owner]
        if len(owned) >= SCAN_LIMIT_PER_OWNER:
            raise ScanQuotaError("当前账号有两个未完成的预览，请先完成或等待过期")
        if len(SCANS) >= SCAN_LIMIT_TOTAL:
            raise ScanQuotaError("预览任务已满，请稍后重试")
        SCANS[identifier] = Scan(owner, account, ZoneInfo(zone), names, warnings, sessions, expires)
    return {
        "id": identifier,
        "expires_at": expires,
        "session_count": len(sessions),
        "files": names,
        "warnings": warnings,
    }


def owned_scan(owner: str, identifier: str) -> Scan:
    with SCAN_LOCK:
        clean_scans()
        scan = SCANS.get(identifier)
    if scan is None or scan.owner != owner:
        raise LookupError("预览已过期或不存在，请重新选择资料")
    return scan


def discard_scan(owner: str, identifier: str) -> None:
    with SCAN_LOCK:
        scan = SCANS.get(identifier)
        if scan and scan.owner == owner:
            SCANS.pop(identifier)


def scan_sessions(
    scan: Scan,
    query: str,
    offset: int,
    limit: int,
    kind: str = "",
) -> dict:
    visible = [
        item
        for item in scan.sessions.values()
        if query.casefold() in item.title.casefold() and (not kind or item.kind == kind)
    ]
    return {
        "total": len(visible),
        "items": [
            {
                "key": item.key,
                "title": item.title,
                "kind": item.kind,
                "platform": item.platform,
                "count": len(item.messages),
                "participants": [
                    {"id": key, "name": name} for key, name in item.participants.items()
                ][:200],
            }
            for item in visible[offset : offset + limit]
        ],
    }


def window_bounds(data: ChatWindow, zone: ZoneInfo):
    start = datetime.combine(data.since, time.min, zone).astimezone(UTC) if data.since else None
    end = (
        datetime.combine(data.until + timedelta(days=1), time.min, zone).astimezone(UTC)
        if data.until
        else None
    )
    return start, end


def _selected(scan: Scan, data: ArchiveSelection):
    keys = set(data.sessions)
    if not keys <= scan.sessions.keys() or not data.selves.keys() <= keys:
        raise archive.ArchiveError("所选会话或身份已变化")
    start, end = window_bounds(data, scan.zone)
    items = {}
    for key in sorted(keys):
        session = scan.sessions[key]
        if session.kind == "group" and not data.include_groups:
            raise archive.ArchiveError("导入群聊需要单独确认")
        sender = data.selves.get(key)
        if sender and sender not in session.participants:
            raise archive.ArchiveError("本人标识须来自已选会话的稳定发送者 ID")
        items[key] = [
            row
            for row in session.messages
            if (not data.kinds or row.kind in data.kinds)
            and (
                data.include_undated
                if row.instant is None
                else (start is None or row.instant >= start) and (end is None or row.instant < end)
            )
        ]
    return items


def _content(row: archive.Message) -> str:
    return archive.digest(
        row.sender, row.instant.isoformat() if row.instant else None, row.kind, row.text
    )


async def preview(
    db: AsyncSession,
    owner: str,
    selection: ArchiveSelection,
) -> tuple[dict, Scan, dict]:
    scan = owned_scan(owner, str(selection.scan_id))
    chosen = _selected(scan, selection)
    existing = {
        item.source_key: item
        for item in await db.scalars(
            select(Conversation).where(
                Conversation.user_id == owner,
                Conversation.account == scan.account,
                Conversation.source_key.in_(sorted(chosen)),
            )
        )
    }
    sessions = {}
    summary = {
        "selected": 0,
        "new": 0,
        "duplicate": 0,
        "blocked": 0,
        "conflict": 0,
        "undated": 0,
        "unknown_sender": 0,
        "without_stable_id": 0,
    }
    samples = []
    for key, items in chosen.items():
        current = existing.get(key)
        sender = selection.selves.get(key)
        if current and current.self_sender and sender and sender != current.self_sender:
            raise archive.ArchiveError("该会话的本人标识已确认，新增来源不能变更身份")
        prior = {}
        if current:
            for group in chunks(list({item.key for item in items})):
                result = await db.execute(
                    select(
                        Message.source_key,
                        Message.id,
                        Message.forgotten,
                        Message.content_hash,
                    ).where(Message.session_id == current.id, Message.source_key.in_(group))
                )
                prior.update(
                    {row.source_key: (row.id, row.forgotten, row.content_hash) for row in result}
                )
        accepted: dict[str, tuple] = {}
        for row in items:
            row_hash = _content(row)
            summary["selected"] += 1
            summary["undated"] += row.instant is None
            summary["unknown_sender"] += row.sender is None
            summary["without_stable_id"] += not row.stable
            if row.key in accepted:
                summary["duplicate" if accepted[row.key][1] == row_hash else "conflict"] += 1
                continue
            found = prior.get(row.key)
            if found and found[1]:
                summary["blocked"] += 1
                continue
            if found and found[2] != row_hash:
                summary["conflict"] += 1
                continue
            accepted[row.key] = (row, row_hash, found[0] if found else None)
            summary["duplicate" if found else "new"] += 1
            if len(samples) < 12:
                samples.append(
                    {
                        "conversation": scan.sessions[key].title,
                        "sender": row.name,
                        "kind": row.kind,
                        "occurred_at": row.instant,
                        "text": row.text[:280],
                    }
                )
        sessions[key] = (current, accepted)
    fingerprint = archive.digest(
        owner,
        selection.model_dump(mode="json"),
        summary,
        [(key, item.revision if item else None) for key, (item, _) in sessions.items()],
    )
    return (
        {**summary, "fingerprint": fingerprint, "time_zone": scan.zone.key, "samples": samples},
        scan,
        sessions,
    )


async def commit(db: AsyncSession, owner: str, data: ArchiveConfirm) -> dict:
    await check_write_scope(db, owner)
    request_key = str(data.request_key)
    prior = await db.scalar(
        select(Batch).where(Batch.user_id == owner, Batch.request_key == request_key)
    )
    if prior:
        if prior.fingerprint != data.fingerprint or prior.withdrawn_at:
            raise archive.ArchiveError("该次导入确认已用于其他范围或已撤回")
        return _batch(prior)
    summary, scan, sessions = await preview(db, owner, data.selection)
    if summary["fingerprint"] != data.fingerprint:
        raise archive.ArchiveError("预览范围或现有消息已变化，请重新预览")
    if not any(items for _, items in sessions.values()):
        raise archive.ArchiveError("所选范围没有可归档的消息")
    batch = Batch(
        id=str(uuid4()),
        user_id=owner,
        request_key=request_key,
        account=scan.account,
        fingerprint=data.fingerprint,
        time_zone=scan.zone.key,
        filenames=scan.files,
        summary={key: value for key, value in summary.items() if isinstance(value, int)},
        created_at=datetime.now(UTC),
    )
    db.add(batch)
    await db.flush()
    for key, (current, items) in sessions.items():
        if not items:
            continue
        source = scan.sessions[key]
        selected_sender = data.selection.selves.get(key)
        scope_changed = current is None or any(not entry[2] for entry in items.values())
        if current is None:
            current = Conversation(
                id=str(uuid4()),
                user_id=owner,
                account=scan.account,
                source_key=source.key,
                title=source.title,
                kind=source.kind,
                platform=source.platform,
                participants={},
                self_sender=selected_sender,
                revision=0,
            )
            db.add(current)
        elif selected_sender and not current.self_sender:
            current.self_sender = selected_sender
            scope_changed = True
        selected_senders = {row.sender for row, _, _ in items.values()}
        current.participants = {
            **current.participants,
            **{key: name for key, name in source.participants.items() if key in selected_senders},
        }
        if scope_changed:
            current.revision += 1
        await db.flush()
        for group in chunks(list(items.values())):
            rows, links = [], []
            for row, row_hash, existing_id in group:
                message_id = existing_id or str(uuid4())
                if not existing_id:
                    rows.append(
                        {
                            "id": message_id,
                            "session_id": current.id,
                            "source_key": row.key,
                            "sender": row.sender,
                            "sender_name": row.name,
                            "occurred_at": row.instant,
                            "kind": row.kind,
                            "text": row.text,
                            "stable_id": row.stable,
                            "content_hash": row_hash,
                            "external_id": row.external_id,
                            "reply_to": row.reply_to,
                            "format": row.format or "unknown",
                            "format_version": row.format_version or "unknown",
                            "forgotten": False,
                        }
                    )
                links.append(
                    {"batch_id": batch.id, "message_id": message_id, "locator": row.locator}
                )
            if rows:
                await db.execute(insert(Message), rows)
            await db.execute(insert(Link), links)
    await db.commit()
    discard_scan(owner, str(data.selection.scan_id))
    return _batch(batch)


async def create_import_job(
    db: AsyncSession,
    owner: str,
    account: str,
    zone: str,
    request_key: str,
    inputs: list[tuple[str, BinaryIO]],
    title: str,
) -> dict:
    """Parse bounded inputs into durable, owner-scoped staging without touching SCANS."""
    await check_write_scope(db, owner)
    sessions: dict[str, archive.Conversation] = {}
    names: list[str] = []
    hashes: list[str] = []
    total_bytes = total_messages = text_bytes = 0
    warnings: list[dict] = []
    for filename, data in inputs:
        try:
            size, sha = archive.size_and_hash(data)
            total_bytes += size
            if total_bytes > archive.MAX_BYTES:
                raise archive.ArchiveError("全部文件体积超过单次导入上限")
            parsed = archive.parse(filename, data, ZoneInfo(zone), title)
            text_bytes += sum(len(row.text.encode()) for item in parsed for row in item.messages)
            if text_bytes > archive.MAX_BYTES:
                raise archive.ArchiveError("解析后正文总量超过单次导入上限")
            total_messages += sum(len(item.messages) for item in parsed)
            if total_messages > archive.MAX_MESSAGES:
                raise archive.ArchiveError("全部文件消息数超过单次导入上限")
            names.append(filename)
            hashes.append(sha)
            for item in parsed:
                if not item.messages:
                    continue
                current = sessions.get(item.key)
                if current is None:
                    sessions[item.key] = item
                else:
                    current.participants.update(item.participants)
                    current.messages.extend(item.messages)
        except archive.ArchiveError as exc:
            warnings.append({"file": filename, "reason": str(exc)})
    if not sessions:
        raise archive.ArchiveError(warnings[0]["reason"] if warnings else "未找到可以导入的聊天")
    parser_version = "chat-archive-v2"
    source_hash = archive.digest(
        owner,
        account,
        title,
        zone,
        parser_version,
        list(zip(names, hashes, strict=True)),
    )
    prior = await db.scalar(
        select(ImportJob).where(ImportJob.user_id == owner, ImportJob.request_key == request_key)
    )
    if prior is not None:
        if prior.source_hash != source_hash:
            raise archive.ArchiveError("该导入请求已用于其他资料")
        return job_view(prior, warnings)
    now = datetime.now(UTC)
    job = ImportJob(
        id=str(uuid4()),
        user_id=owner,
        request_key=request_key,
        account=account,
        time_zone=zone,
        source_hash=source_hash,
        status="ready_for_review",
        filenames=names,
        byte_count=total_bytes,
        message_count=total_messages,
        cursor=0,
        error=None,
        revision=1,
        expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
        manifest={"inputs": list(zip(names, hashes, strict=True)), "input_order": names},
        parser_version=parser_version,
        source_title=title,
    )
    db.add(job)
    await db.flush()
    for session in sessions.values():
        seen: dict[str, str] = {}
        for ordinal, row in enumerate(session.messages):
            scope_key = archive.digest(session.key, row.key)
            content_hash = _content(row)
            conflict = None
            if scope_key in seen:
                if seen[scope_key] == content_hash:
                    continue
                conflict = "同来源标识出现不同正文"
                scope_key = archive.digest(scope_key, content_hash)
            seen[archive.digest(session.key, row.key)] = content_hash
            db.add(
                StagedMessage(
                    id=str(uuid4()),
                    job_id=job.id,
                    user_id=owner,
                    ordinal=ordinal,
                    session_key=session.key,
                    title=session.title,
                    kind=session.kind,
                    platform=session.platform,
                    sender=row.sender,
                    sender_name=row.name,
                    occurred_at=row.instant,
                    message_type=row.kind,
                    text=row.text,
                    stable_id=row.stable,
                    source_key=row.key,
                    content_hash=content_hash,
                    external_id=row.external_id,
                    reply_to=row.reply_to,
                    format=row.format or "unknown",
                    format_version=row.format_version or "unknown",
                    locator=row.locator,
                    imported=False,
                    scope_key=scope_key,
                    conflict=conflict,
                    hash_conflict=conflict is not None,
                )
            )
    if any(item.conflict for item in db.new if isinstance(item, StagedMessage)):
        job.conflict_report = [
            {
                "session_key": item.session_key,
                "source_key": item.source_key,
                "reason": item.conflict,
            }
            for item in db.new
            if isinstance(item, StagedMessage) and item.conflict
        ]
    await db.commit()
    return job_view(job, warnings)


def _in_window(row: StagedMessage, job: ImportJob, selection: dict) -> bool:
    since, until = selection.get("since"), selection.get("until")
    if row.occurred_at is None:
        return bool(selection.get("include_undated", True))
    moment = row.occurred_at
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    day = moment.astimezone(ZoneInfo(job.time_zone)).date()
    if since and day < date_cls.fromisoformat(str(since)):
        return False
    if until and day > date_cls.fromisoformat(str(until)):
        return False
    return True


def _in_scope(row: StagedMessage, job: ImportJob, selection: dict) -> bool:
    """One scope predicate shared by preview counting and commit publication."""
    if row.conflict or not _in_window(row, job, selection):
        return False
    kinds = selection.get("kinds") or []
    if kinds and row.message_type not in kinds:
        return False
    if not selection.get("include_groups", False) and row.kind == "group":
        return False
    return True


async def preview_import_selection(
    db: AsyncSession,
    owner: str,
    identifier: str,
    selection: dict,
    *,
    persist: bool = True,
) -> dict:
    """Fixed selection for a durable job; no in-memory scan state is authoritative."""
    job = await owned_job(db, owner, identifier)
    if job.status not in ("ready_for_review", "paused"):
        raise archive.ArchiveError("该导入任务不能预览")
    if archives_expired(job):
        job.status = "expired"
        await db.flush()
        raise archive.ArchiveError("导入任务已过期，请重新上传")
    sessions = [str(value) for value in selection.get("sessions", [])]
    selves = {str(key): str(value) for key, value in (selection.get("selves") or {}).items()}
    if not sessions:
        raise archive.ArchiveError("请选择至少一个会话")
    rows = (
        await db.scalars(
            select(StagedMessage)
            .where(
                StagedMessage.job_id == job.id,
                StagedMessage.session_key.in_(sessions),
                StagedMessage.imported.is_(False),
            )
            .order_by(StagedMessage.session_key, StagedMessage.ordinal)
        )
    ).all()
    selected = 0
    unknown = 0
    for row in rows:
        if row.occurred_at is None:
            unknown += 1
        if not _in_scope(row, job, selection):
            continue
        selected += 1
    fixed = {
        "sessions": sessions,
        "selves": selves,
        "kinds": sorted(selection.get("kinds") or []),
        "include_groups": bool(selection.get("include_groups", False)),
        "since": selection.get("since"),
        "until": selection.get("until"),
        "include_undated": selection.get("include_undated", True),
    }
    fingerprint = archive.digest(
        owner,
        job.id,
        job.revision,
        job.source_hash,
        fixed["sessions"],
        fixed["selves"],
        fixed["kinds"],
        fixed["include_groups"],
        fixed["since"],
        fixed["until"],
        fixed["include_undated"],
    )
    if persist:
        job.manifest = {**(job.manifest or {}), "selection": fixed}
        await db.commit()
    return {
        "fingerprint": fingerprint,
        "selected": selected,
        "unknown_date": unknown,
        "conflicts": len([row for row in rows if row.conflict]),
        "sessions": sessions,
        "selves": selves,
    }


def archives_expired(job: ImportJob) -> bool:
    return utc(job.expires_at) <= datetime.now(UTC)


async def commit_import_selection(
    db: AsyncSession,
    owner: str,
    identifier: str,
    fingerprint: str,
    request_key: str,
) -> dict:
    """Publish only after the whole selection has been written in one transaction."""
    await check_write_scope(db, owner)
    job = await owned_job(db, owner, identifier)
    if archives_expired(job):
        raise archive.ArchiveError("导入任务已过期，请重新上传")
    if job.status not in ("ready_for_review", "paused"):
        if job.published_batch_id and job.status == "completed":
            return {"batch_id": job.published_batch_id, "replayed": True}
        raise archive.ArchiveError("该导入任务不能提交")
    rows = (
        await db.scalars(
            select(StagedMessage)
            .where(StagedMessage.job_id == job.id, StagedMessage.imported.is_(False))
            .order_by(StagedMessage.session_key, StagedMessage.ordinal)
        )
    ).all()
    selection = (job.manifest or {}).get("selection") or {}
    if not selection.get("sessions"):
        raise archive.ArchiveError("请先预览导入范围")
    rows = [
        row for row in rows
        if row.session_key in set(selection["sessions"]) and _in_scope(row, job, selection)
    ]
    preview = await preview_import_selection(db, owner, identifier, selection, persist=False)
    if fingerprint != preview["fingerprint"]:
        raise archive.ArchiveError("导入范围已变化，请重新预览")
    if not preview["selected"]:
        raise archive.ArchiveError("所选范围内没有可发布的消息")
    now = datetime.now(UTC)
    existing_batch = await db.scalar(
        select(Batch).where(Batch.user_id == owner, Batch.request_key == request_key)
    )
    if existing_batch is not None:
        return {"batch_id": existing_batch.id, "replayed": True}
    platform = rows[0].platform or "unknown"
    account = await db.scalar(
        select(SourceAccount).where(
            SourceAccount.user_id == owner,
            SourceAccount.platform == platform,
            SourceAccount.account_uuid == archive.digest(owner, platform, job.account),
        )
    )
    if account is None:
        account = SourceAccount(
            id=str(uuid4()),
            user_id=owner,
            platform=platform,
            account_uuid=archive.digest(owner, platform, job.account),
            display_name=job.account,
            identity_revision=1,
            created_at=now,
        )
        db.add(account)
        await db.flush()
    batch = Batch(
        id=str(uuid4()),
        user_id=owner,
        request_key=request_key,
        fingerprint=job.source_hash,
        account=job.account,
        time_zone=job.time_zone,
        filenames=job.filenames,
        summary={
            "messages": preview["selected"],
            "sessions": len(selection["sessions"]),
            "conflicts": preview["conflicts"],
        },
        created_at=now,
        publication_state="published",
    )
    db.add(batch)
    await db.flush()
    known_sessions: dict[str, Conversation] = {}
    claimed_legacy: set[str] = set()
    published = 0
    for row in rows:
        if row.conflict or not _in_window(row, job, selection):
            continue
        conversation = known_sessions.get(row.session_key)
        if conversation is None:
            source_key = archive.digest(owner, account.id, row.session_key)
            conversation = await db.scalar(
                select(Conversation).where(
                    Conversation.user_id == owner,
                    Conversation.account_id == account.id,
                    Conversation.source_key == source_key,
                )
            )
            if conversation is None:
                # K01: only adopt a legacy session by its exact legacy source_key
                # (the pre-migration conversation key equals row.session_key).
                # NEVER match on title/platform/kind — distinct contacts may share
                # a display name, and auto-merging them corrupts identity.
                conversation = await db.scalar(
                    select(Conversation).where(
                        Conversation.user_id == owner,
                        Conversation.account_id.is_(None),
                        Conversation.source_key == row.session_key,
                        Conversation.id.notin_(claimed_legacy) if claimed_legacy else True,
                    ).order_by(Conversation.id)
                )
                if conversation is not None:
                    claimed_legacy.add(conversation.id)
                    conversation.source_key = source_key
                    conversation.account_id = account.id
                    conversation.account_uuid = account.account_uuid
                    conversation.source_generation = (conversation.source_generation or 1) + 1
                    conversation.revision += 1
            if conversation is None:
                conversation = Conversation(
                    id=str(uuid4()),
                    user_id=owner,
                    account=job.account,
                    source_key=source_key,
                    title=row.title,
                    kind=row.kind,
                    platform=row.platform,
                    participants={},
                    self_sender=None,
                    identity_revision=1,
                    account_id=account.id,
                    account_uuid=account.account_uuid,
                    source_generation=1,
                    revision=1,
                )
                db.add(conversation)
                await db.flush()
            known_sessions[row.session_key] = conversation
        self_sender = (
            selection["selves"] if selection["selves"] else job.manifest.get("selves", {})
        ).get(row.session_key)
        if self_sender and not conversation.self_sender:
            conversation.self_sender = self_sender
            conversation.participants = {**conversation.participants, "self": self_sender}
            await upsert_binding(
                db, owner, account, row.session_key, self_sender, "self", "导入确认"
            )
        logical_key = archive.digest(account.id, conversation.id, row.external_id or row.source_key)
        message = await db.scalar(
            select(Message).where(
                Message.session_id == conversation.id, Message.source_key == logical_key
            )
        )
        if message is None:
            # Adopt a legacy message that still carries the pre-migration source_key.
            message = await db.scalar(
                select(Message).where(
                    Message.session_id == conversation.id,
                    Message.source_key == row.source_key,
                )
            )
            if message is not None:
                message.source_key = logical_key
                message.source_version = row.content_hash
                message.account_id = account.id
        if message is not None:
            if message.content_hash != row.content_hash or message.forgotten:
                continue
        else:
            message = Message(
                id=str(uuid4()),
                session_id=conversation.id,
                source_key=logical_key,
                sender=row.sender,
                sender_name=row.sender_name,
                occurred_at=row.occurred_at,
                text=row.text,
                kind=row.message_type,
                stable_id=row.stable_id,
                content_hash=row.content_hash,
                external_id=row.external_id,
                reply_to=row.reply_to,
                format=row.format,
                format_version=row.format_version,
                forgotten=False,
                source_version=row.content_hash,
                subject="self" if self_sender and row.sender == self_sender else "unknown",
                account_id=account.id,
            )
            db.add(message)
            await db.flush()
        db.add(Link(batch_id=batch.id, message_id=message.id, locator=row.locator))
        row.imported = True
        # Retain only the receipt; do not keep a second copy of the chat body.
        row.text = ""
        published += 1
    # K02: terminal state erases every staged body, including unselected,
    # conflicting and duplicate rows. Keep only no-body receipts.
    await db.execute(
        update(StagedMessage)
        .where(StagedMessage.job_id == job.id, StagedMessage.text != "")
        .values(text="")
    )
    job.status, job.revision = "completed", job.revision + 1
    job.published_batch_id = batch.id
    job.updated_at = now
    await db.commit()
    return {"batch_id": batch.id, "published": published, "replayed": False}


async def upsert_binding(
    db: AsyncSession,
    owner: str,
    account: SourceAccount,
    scope_key: str,
    raw_sender: str,
    confirmed_as: str,
    confirmed_by: str,
) -> Binding:
    # K04: revisions must increment per (owner, scope, raw_sender), otherwise a
    # second confirmation (or A→B→A) collides with the unique constraint.
    max_revision = await db.scalar(
        select(func.max(Binding.binding_revision)).where(
            Binding.user_id == owner,
            Binding.scope_key == scope_key,
            Binding.raw_sender == raw_sender,
        )
    )
    revision = int(max_revision or 0) + 1
    binding = Binding(
        id=str(uuid4()),
        user_id=owner,
        account_uuid=account.account_uuid,
        scope_key=scope_key,
        raw_sender=raw_sender,
        display_label=raw_sender,
        confirmed_as=confirmed_as,
        binding_revision=revision,
        confirmed_by=confirmed_by,
        created_at=datetime.now(UTC),
    )
    db.add(binding)
    await db.flush()
    return binding


async def confirm_participant_binding(
    db: AsyncSession,
    owner: str,
    session_id: str,
    raw_sender: str,
    confirmed_as: str,
    reason: str,
) -> dict:
    """Identity correction is an explicit revision with immediate invalidation."""
    from app.services import chat_analysis

    await check_write_scope(db, owner)
    session = await owned_session(db, owner, session_id)
    binding = await upsert_binding(
        db,
        owner,
        SourceAccount(
            id="",
            user_id=owner,
            platform=session.platform,
            account_uuid=session.account_uuid or "",
            display_name=session.account,
            identity_revision=session.identity_revision,
            created_at=datetime.now(UTC),
        ),
        session.source_key,
        raw_sender,
        confirmed_as,
        reason,
    )
    session.identity_revision += 1
    session.source_generation += 1
    former_self = session.self_sender
    if confirmed_as == "self":
        session.self_sender = raw_sender
    elif session.self_sender == raw_sender:
        session.self_sender = None
    # Both ends of the correction change meaning: the former "self" speaker's
    # statements were analysed as the user's own, and the newly confirmed one's
    # subject changes from other/unknown to self. Invalidate both.
    touched_senders = {value for value in (former_self, raw_sender) if value}
    affected = (
        await db.scalars(
            select(Message.id).where(
                Message.session_id == session.id,
                Message.sender.in_(touched_senders),
                Message.forgotten.is_(False),
            )
        )
    ).all()
    if affected:
        await chat_analysis.invalidate_messages(db, owner, list(affected), reason)
    await db.flush()
    return {
        "affected_messages": len(affected),
        "binding_revision": binding.binding_revision,
        "identity_revision": session.identity_revision,
    }


def job_view(row: ImportJob, warnings: list[dict] | None = None) -> dict:
    return {
        "id": row.id,
        "account": row.account,
        "time_zone": row.time_zone,
        "status": row.status,
        "filenames": row.filenames,
        "byte_count": row.byte_count,
        "message_count": row.message_count,
        "cursor": row.cursor,
        "error": row.error,
        "revision": row.revision,
        "expires_at": utc(row.expires_at),
        "created_at": utc(row.created_at),
        "warnings": warnings or [],
    }


async def purge_expired_staged(db: AsyncSession, owner: str) -> None:
    """Expired drafts must not retain the chat body; keep only the receipt columns."""
    now = datetime.now(UTC)
    expired = (await db.scalars(
        select(ImportJob.id).where(
            ImportJob.user_id == owner,
            ImportJob.expires_at <= now,
            ImportJob.status.notin_(("completed", "cancelled", "expired")),
        )
    )).all()
    if not expired:
        return
    await db.execute(
        update(StagedMessage)
        .where(StagedMessage.job_id.in_(expired), StagedMessage.text != "")
        .values(text="")
    )
    await db.execute(
        update(ImportJob)
        .where(ImportJob.id.in_(expired))
        .values(status="expired", error="导入任务已过期，正文已清理")
    )
    await db.flush()


async def job_page(db: AsyncSession, owner: str, offset: int, limit: int) -> list[dict]:
    await purge_expired_staged(db, owner)
    rows = await db.scalars(
        select(ImportJob)
        .where(ImportJob.user_id == owner)
        .order_by(ImportJob.created_at.desc(), ImportJob.id)
        .offset(offset)
        .limit(limit)
    )
    return [job_view(row) for row in rows]


async def owned_job(db: AsyncSession, owner: str, identifier: str) -> ImportJob:
    row = await db.get(ImportJob, identifier, populate_existing=True)
    if row is None or row.user_id != owner:
        raise LookupError("找不到该导入任务")
    return row


async def staged_page(
    db: AsyncSession, owner: str, identifier: str, offset: int, limit: int
) -> dict:
    job = await owned_job(db, owner, identifier)
    total = await db.scalar(select(func.count()).where(StagedMessage.job_id == job.id)) or 0
    rows = await db.scalars(
        select(StagedMessage)
        .where(StagedMessage.job_id == job.id)
        .order_by(StagedMessage.session_key, StagedMessage.ordinal)
        .offset(offset)
        .limit(limit)
    )
    return {
        "total": total,
        "next_offset": offset + limit if offset + limit < total else None,
        "items": [
            {
                "id": row.id,
                "session_key": row.session_key,
                "title": row.title,
                "ordinal": row.ordinal,
                "sender": row.sender,
                "sender_name": row.sender_name,
                "occurred_at": utc(row.occurred_at),
                "message_type": row.message_type,
                "text": row.text,
                "reply_to": row.external_id if row.reply_to is None else row.reply_to,
                "format": row.format,
                "format_version": row.format_version,
                "imported": row.imported,
            }
            for row in rows
        ],
    }


async def cancel_import_job(db: AsyncSession, owner: str, identifier: str, revision: int) -> dict:
    await check_write_scope(db, owner)
    job = await owned_job(db, owner, identifier)
    if job.revision != revision:
        raise archive.ArchiveError("导入任务已变化，请刷新后重试")
    if job.status in ("completed", "cancelled", "expired"):
        raise archive.ArchiveError("该导入任务已经结束")
    job.status, job.revision, job.error = "cancelled", job.revision + 1, "用户取消"
    job.updated_at = datetime.now(UTC)
    await db.execute(delete(StagedMessage).where(StagedMessage.job_id == job.id))
    await db.commit()
    return job_view(job)


def _batch(row: Batch) -> dict:
    return {
        "id": row.id,
        "account": row.account,
        "time_zone": row.time_zone,
        "files": row.filenames,
        "created_at": utc(row.created_at),
        "summary": row.summary,
    }


async def batches(db: AsyncSession, owner: str, offset: int, limit: int) -> list[dict]:
    result = await db.scalars(
        select(Batch)
        .where(Batch.user_id == owner, Batch.withdrawn_at.is_(None))
        .order_by(Batch.created_at.desc(), Batch.id)
        .offset(offset)
        .limit(limit)
    )
    return [_batch(row) for row in result]


async def owned_session(db: AsyncSession, owner: str, session_id: str) -> Conversation:
    row = await db.get(Conversation, session_id, populate_existing=True)
    if row is None or row.user_id != owner:
        raise LookupError("找不到该会话")
    return row


async def session_page(
    db: AsyncSession, owner: str, offset: int, limit: int, query: str
) -> list[dict]:
    present = (
        select(Message.id)
        .where(
            Message.session_id == Conversation.id,
            Message.forgotten.is_(False),
        )
        .exists()
    )
    rows = await db.scalars(
        select(Conversation)
        .where(
            Conversation.user_id == owner,
            present,
            Conversation.title.icontains(query, autoescape=True),
        )
        .order_by(Conversation.title, Conversation.id)
        .offset(offset)
        .limit(limit)
    )
    return [
        {
            "id": row.id,
            "title": row.title,
            "kind": row.kind,
            "platform": row.platform,
            "account": row.account,
            "self_confirmed": bool(row.self_sender),
            "revision": row.revision,
        }
        for row in rows
    ]


def message_view(row: Message, session: Conversation) -> dict:
    return {
        "id": row.id,
        "sender": row.sender_name,
        "kind": row.kind,
        "text": row.text,
        "self": bool(row.sender and row.sender == session.self_sender),
        "occurred_at": utc(row.occurred_at),
        "stable_id": row.stable_id,
        "external_id": row.external_id,
        "reply_to": row.reply_to,
        "format": row.format,
    }


async def message_page(
    db: AsyncSession,
    session: Conversation,
    window: ChatWindow,
    zone: str,
    *,
    offset: int,
    limit: int,
    query: str = "",
    kind: str = "",
    only_self: bool = False,
    cursor: str = "",
) -> dict:
    statement = select(Message).where(
        Message.session_id == session.id, Message.forgotten.is_(False)
    )
    if query:
        statement = statement.where(Message.text.icontains(query, autoescape=True))
    if kind:
        statement = statement.where(Message.kind == kind)
    if only_self:
        statement = statement.where(
            Message.sender == session.self_sender, Message.sender.is_not(None)
        )
    start, end = window_bounds(window, ZoneInfo(zone))
    if not window.include_undated:
        statement = statement.where(Message.occurred_at.is_not(None))
    if start:
        statement = statement.where(
            or_(Message.occurred_at >= start, Message.occurred_at.is_(None))
        )
    if end:
        statement = statement.where(or_(Message.occurred_at < end, Message.occurred_at.is_(None)))
    if cursor:
        boundary, separator, message_id = cursor.partition("|")
        try:
            if not separator or offset:
                raise ValueError()
            UUID(message_id)
            occurred_at = datetime.fromisoformat(boundary) if boundary else None
            if occurred_at is not None and occurred_at.tzinfo is None:
                raise ValueError()
        except ValueError as exc:
            raise archive.ArchiveError("消息分页标记无效") from exc
        if occurred_at is None:
            statement = statement.where(Message.occurred_at.is_(None), Message.id < message_id)
        else:
            statement = statement.where(
                or_(
                    Message.occurred_at < occurred_at,
                    and_(Message.occurred_at == occurred_at, Message.id < message_id),
                    Message.occurred_at.is_(None),
                )
            )
    rows = list(
        await db.scalars(
            statement.order_by(
                Message.occurred_at.desc().nulls_last(),
                Message.id.desc(),
            )
            .offset(offset)
            .limit(limit + 1)
        )
    )
    next_cursor = None
    if len(rows) > limit:
        row = rows[limit - 1]
        boundary = utc(row.occurred_at).isoformat() if row.occurred_at else ""
        next_cursor = boundary + "|" + row.id
    return {
        "items": [message_view(row, session) for row in rows[:limit]],
        "next_offset": offset + limit if next_cursor and not cursor else None,
        "next_cursor": next_cursor,
    }


async def revoke_batch(db: AsyncSession, owner: str, identifier: str, *, apply: bool) -> dict:
    if apply:
        await check_write_scope(db, owner)
    batch = await db.get(Batch, identifier, populate_existing=True)
    if batch is None or batch.user_id != owner or batch.withdrawn_at:
        raise LookupError("找不到该导入来源")
    linked = select(Link.message_id).where(Link.batch_id == identifier)
    second = select(Link.message_id).where(
        Link.message_id == Message.id, Link.batch_id != identifier
    )
    lost = list(
        await db.scalars(
            select(Message.id).where(
                Message.id.in_(linked),
                ~second.exists(),
            )
        )
    )
    retained = (await db.scalar(select(func.count()).select_from(linked.subquery())) or 0) - len(
        lost
    )
    if apply:
        batch.withdrawn_at = datetime.now(UTC)
        batch.filenames = []
        await db.execute(delete(Link).where(Link.batch_id == identifier))
        await _forget_messages(db, owner, lost, tombstone=False)
        await db.commit()
    return {"lost": len(lost), "retained": retained}


async def forget_message(db: AsyncSession, owner: str, session_id: str, message_id: str) -> None:
    await check_write_scope(db, owner)
    await owned_session(db, owner, session_id)
    row = await db.get(Message, message_id, populate_existing=True)
    if row is None or row.session_id != session_id or row.forgotten:
        raise LookupError("找不到该消息")
    await _forget_messages(db, owner, [message_id], tombstone=True)
    await db.commit()


async def _forget_messages(
    db: AsyncSession, owner: str, ids: list[str], *, tombstone: bool
) -> None:
    from app.services.chat_analysis import invalidate_messages

    for group in chunks(ids):
        # K03: do NOT clear staged bodies by content hash. An identical body in
        # another session/job is an independent source; published staged rows
        # already had their body cleared at commit time, and unpublished rows
        # are separate drafts that deletion of a formal message must not touch.
        keys = select(Message.session_id).where(Message.id.in_(group))
        await db.execute(
            update(Conversation)
            .where(Conversation.id.in_(keys))
            .values(
                revision=Conversation.revision + 1,
            )
        )
        await invalidate_messages(db, owner, group, "消息已忘记或删除", erase=True)
        await db.execute(delete(Link).where(Link.message_id.in_(group)))
        if tombstone:
            await db.execute(
                update(Message)
                .where(Message.id.in_(group))
                .values(
                    forgotten=True,
                    text="",
                    sender=None,
                    sender_name=None,
                    occurred_at=None,
                    content_hash="",
                )
            )
        else:
            await db.execute(delete(Message).where(Message.id.in_(group)))


async def purge(db: AsyncSession, owner: str) -> None:
    from app.models.chat_archive import (
        ChatAnalysisAttempt,
        ChatAnalysisCoverage,
        ChatAnalysisJob,
        ChatAnalysisJobSession,
        ChatAnalysisRun,
        ChatAnalysisRunInsight,
        ChatAnalysisShard,
        ChatInsight,
        ChatInsightCitation,
        ChatInsightTopic,
        ChatInsightTopicMembership,
        ChatParticipantBinding,
        ChatSourceAccount,
    )

    tasks = select(ChatAnalysisRun.id).where(ChatAnalysisRun.user_id == owner)
    insights = select(ChatInsight.id).where(ChatInsight.user_id == owner)
    jobs = select(ChatAnalysisJob.id).where(ChatAnalysisJob.user_id == owner)
    sources = select(Batch.id).where(Batch.user_id == owner)
    sessions = select(Conversation.id).where(Conversation.user_id == owner)
    from app.models.personal_dependency import PersonalDependency
    from app.models.personal_profile import PersonalImportMessageSource

    topics = select(ChatInsightTopic.id).where(ChatInsightTopic.user_id == owner)
    for query in (
        delete(ChatInsightTopicMembership).where(ChatInsightTopicMembership.topic_id.in_(topics)),
        delete(ChatInsightTopic).where(ChatInsightTopic.user_id == owner),
        delete(PersonalDependency).where(PersonalDependency.owner_id == owner),
        delete(PersonalImportMessageSource).where(PersonalImportMessageSource.owner_id == owner),
        delete(ChatAnalysisAttempt).where(ChatAnalysisAttempt.user_id == owner),
        delete(ChatInsightCitation).where(ChatInsightCitation.insight_id.in_(insights)),
        delete(ChatAnalysisRunInsight).where(ChatAnalysisRunInsight.run_id.in_(tasks)),
        delete(ChatInsight).where(ChatInsight.user_id == owner),
        delete(ChatAnalysisShard).where(ChatAnalysisShard.run_id.in_(tasks)),
        delete(ChatAnalysisCoverage).where(ChatAnalysisCoverage.user_id == owner),
        delete(ChatAnalysisJobSession).where(ChatAnalysisJobSession.job_id.in_(jobs)),
        delete(ChatAnalysisRun).where(ChatAnalysisRun.user_id == owner),
        delete(ChatAnalysisJob).where(ChatAnalysisJob.user_id == owner),
        delete(StagedMessage).where(StagedMessage.user_id == owner),
        delete(ImportJob).where(ImportJob.user_id == owner),
        delete(Link).where(Link.batch_id.in_(sources)),
        delete(Message).where(Message.session_id.in_(sessions)),
        delete(Batch).where(Batch.user_id == owner),
        delete(Conversation).where(Conversation.user_id == owner),
        delete(ChatParticipantBinding).where(ChatParticipantBinding.user_id == owner),
        delete(ChatSourceAccount).where(ChatSourceAccount.user_id == owner),
    ):
        await db.execute(query)
    with SCAN_LOCK:
        for identifier in [key for key, scan in SCANS.items() if scan.owner == owner]:
            SCANS.pop(identifier)


async def export_archive(db: AsyncSession, owner: str) -> dict:
    """User-accessible chat archive data; no tokens, secrets or credentials."""
    from app.models.chat_archive import (
        ChatAnalysisAttempt,
        ChatAnalysisCoverage,
        ChatAnalysisRun,
        ChatInsight,
        ChatInsightCitation,
        ChatSourceAccount,
    )

    sessions = select(Conversation.id).where(Conversation.user_id == owner)
    insights = select(ChatInsight.id).where(ChatInsight.user_id == owner)
    sources = select(Batch.id).where(Batch.user_id == owner)
    queries = {
        "batches": select(Batch).where(Batch.user_id == owner).order_by(Batch.id),
        "sessions": select(Conversation)
        .where(Conversation.user_id == owner)
        .order_by(Conversation.id),
        "messages": select(Message).where(Message.session_id.in_(sessions)).order_by(Message.id),
        "links": select(Link)
        .where(Link.batch_id.in_(sources))
        .order_by(Link.batch_id, Link.message_id),
        "import_jobs": select(ImportJob).where(ImportJob.user_id == owner).order_by(ImportJob.id),
        "staged_messages": select(StagedMessage)
        .where(StagedMessage.user_id == owner)
        .order_by(StagedMessage.id),
        "insights": select(ChatInsight)
        .where(ChatInsight.user_id == owner)
        .order_by(ChatInsight.id),
        "citations": select(ChatInsightCitation)
        .where(ChatInsightCitation.insight_id.in_(insights))
        .order_by(ChatInsightCitation.insight_id, ChatInsightCitation.message_id),
        "analysis_runs": select(ChatAnalysisRun)
        .where(ChatAnalysisRun.user_id == owner)
        .order_by(ChatAnalysisRun.id),
        "coverage": select(ChatAnalysisCoverage)
        .where(ChatAnalysisCoverage.user_id == owner)
        .order_by(ChatAnalysisCoverage.id),
        "attempts": select(ChatAnalysisAttempt)
        .where(ChatAnalysisAttempt.user_id == owner)
        .order_by(ChatAnalysisAttempt.id),
        "accounts": select(ChatSourceAccount)
        .where(ChatSourceAccount.user_id == owner)
        .order_by(ChatSourceAccount.id),
    }
    result: dict = {}
    for name, query in queries.items():
        model = query.column_descriptions[0]["entity"]
        rows = (await db.scalars(query)).all()
        result[name] = [
            {column.name: getattr(row, column.name) for column in model.__table__.columns}
            for row in rows
        ]
    return result
