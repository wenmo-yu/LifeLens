"""Local-only parsing for S2 personal source imports.

Parsing never calls a model and never executes imported content. ZIP members are
checked for path traversal, links, entry count and expanded size before reading.
"""

import base64
import binascii
import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import PurePosixPath

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_profile import PersonalImportBatch, PersonalImportMessage
from app.runtime.store import check_write_scope, dialect_insert, scope
from app.schemas.personal_import import (
    ImportBatchRead,
    ImportCommit,
    ImportDraft,
    ImportPreview,
    MessagePreview,
)

MAX_SOURCE_BYTES = 20 * 1024 * 1024
MAX_ZIP_BYTES = 50 * 1024 * 1024
MAX_ZIP_ENTRIES = 200
MAX_MESSAGES = 10_000
INSERT_BATCH_SIZE = 80
PERSONAL_IMPORT_DELETION = "personal-import-deletion"

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{16,}", re.IGNORECASE),
    re.compile(r"\b[0-9a-f]{32,}\b", re.IGNORECASE),
)


class ImportError(ValueError):
    pass


def _check_count(count: int) -> None:
    if count > MAX_MESSAGES:
        raise ImportError(f"单次最多导入 {MAX_MESSAGES} 条消息，请拆分文件后重新导入")


@dataclass
class ParsedMessage:
    identity: str
    content_version: str
    message_id: str | None
    parent_id: str | None
    role: str
    branch: str
    occurred_at: datetime | None
    content: str
    primary_branch: bool = True


@dataclass
class ParsedSource:
    source_format: str
    source_hash: str
    conversations: int
    messages: list[ParsedMessage] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)


def redact(text: str) -> str:
    result = text
    for pattern in SECRET_PATTERNS:
        result = pattern.sub("[已隐藏凭据]", result)
    return result


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, (int, float, str)) or isinstance(value, bool):
        return None
    try:
        if isinstance(value, str):
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            parsed = datetime.fromtimestamp(value, UTC)
    except (ValueError, OverflowError, OSError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _parts_text(parts: object) -> str:
    if isinstance(parts, str):
        return parts
    if isinstance(parts, dict):
        parts = parts.get("parts", parts.get("text", []))
    if not isinstance(parts, list):
        return ""
    chunks: list[str] = []
    for part in parts:
        if isinstance(part, str):
            chunks.append(part)
        elif isinstance(part, dict):
            for key in ("text", "content", "value"):
                value = part.get(key)
                if isinstance(value, str):
                    chunks.append(value)
                    break
    return "\n".join(chunk for chunk in chunks if chunk)


def _role(value: object) -> str:
    if isinstance(value, str):
        return value.lower()
    if isinstance(value, dict):
        for key in ("role", "name"):
            role = value.get(key)
            if isinstance(role, str):
                return role.lower()
    return "unknown"


def _message(
    *,
    conversation: str,
    message_id: str | None,
    parent_id: str | None,
    role: str,
    content: str,
    occurred_at: datetime | None,
    branch: str,
    primary: bool,
) -> ParsedMessage:
    clean = redact(content).strip()
    version = _digest(clean)
    identity = message_id or _digest("|".join([conversation, parent_id or "", role, version]))
    return ParsedMessage(
        identity=identity[:128],
        content_version=version,
        message_id=message_id,
        parent_id=parent_id,
        role=role,
        branch=branch[:128],
        occurred_at=occurred_at,
        content=clean,
        primary_branch=primary,
    )


def _parse_chatgpt(data: object, source_hash: str) -> ParsedSource:
    conversations = data.get("conversations") if isinstance(data, dict) else None
    if not isinstance(conversations, list):
        raise ImportError("未识别的 ChatGPT 导出格式，请提供包含 conversations 的 JSON")
    _check_count(len(conversations))
    parsed = ParsedSource("chat", source_hash, len(conversations))
    for conversation in conversations:
        if not isinstance(conversation, dict):
            parsed.unsupported.append("跳过非对象会话")
            continue
        conv_id = str(conversation.get("id") or _digest(json.dumps(conversation, sort_keys=True)))
        mapping = conversation.get("mapping")
        if not isinstance(mapping, dict):
            parsed.unsupported.append("会话缺少 mapping，已跳过")
            continue
        current = conversation.get("current_node")
        primary: set[str] = set()
        if isinstance(current, str) and current in mapping:
            node: str | None = current
            while node and node in mapping and node not in primary:
                primary.add(node)
                node = mapping[node].get("parent")
        else:
            leaves = [
                key for key, value in mapping.items()
                if isinstance(value, dict) and not value.get("children")
            ]
            if leaves:
                newest = max(
                    leaves,
                    key=lambda key: _timestamp(mapping[key].get("message", {}).get("create_time"))
                    or datetime.min.replace(tzinfo=UTC),
                )
                node = newest
                while node and node in mapping and node not in primary:
                    primary.add(node)
                    node = mapping[node].get("parent")
        for key, entry in mapping.items():
            if not isinstance(entry, dict):
                continue
            message = entry.get("message")
            if not isinstance(message, dict):
                continue
            content = _parts_text(message.get("content"))
            if not content.strip():
                continue
            _check_count(len(parsed.messages) + 1)
            role = _role(message.get("author"))
            parsed.messages.append(_message(
                conversation=conv_id,
                message_id=str(key),
                parent_id=str(entry.get("parent")) if entry.get("parent") else None,
                role=role,
                content=content,
                occurred_at=_timestamp(message.get("create_time")),
                branch="current" if key in primary else "alternate",
                primary=key in primary,
            ))
    return parsed


def _parse_generic_messages(data: object, source_hash: str) -> ParsedSource:
    if isinstance(data, dict):
        items = data.get("messages")
    else:
        items = data
    if not isinstance(items, list):
        raise ImportError("JSON 需为消息数组或包含 conversations 的导出")
    _check_count(len(items))
    parsed = ParsedSource("json", source_hash, 1)
    for item in items:
        if not isinstance(item, dict):
            parsed.unsupported.append("跳过非对象消息")
            continue
        content = str(item.get("content") or item.get("text") or item.get("body") or "")
        if not content.strip():
            continue
        parsed.messages.append(_message(
            conversation="generic",
            message_id=str(item["id"]) if item.get("id") else None,
            parent_id=str(item["parent_id"]) if item.get("parent_id") else None,
            role=_role(item.get("role") or item.get("author")),
            content=content,
            occurred_at=_timestamp(item.get("create_time") or item.get("timestamp")),
            branch="default",
            primary=True,
        ))
    return parsed


_MD_ROLE = re.compile(
    r"^\s*(?:\*\*)?(用户|我|User|Human|助手|Assistant|AI)(?:\*\*)?\s*[:：]\s*(.*)$",
    re.IGNORECASE,
)


def _parse_markdown(text: str, source_hash: str) -> ParsedSource:
    parsed = ParsedSource("markdown", source_hash, 1)
    role = "user"
    lines: list[str] = []
    labels = {"用户": "user", "我": "user", "user": "user", "human": "user",
              "助手": "assistant", "assistant": "assistant", "ai": "assistant"}

    def flush() -> None:
        content = "\n".join(lines).strip()
        if content:
            _check_count(len(parsed.messages) + 1)
            parsed.messages.append(_message(
                conversation="markdown", message_id=None, parent_id=None, role=role,
                content=content, occurred_at=None, branch="default", primary=True,
            ))
        lines.clear()

    for line in text.splitlines():
        match = _MD_ROLE.match(line)
        if match:
            flush()
            role = labels.get(match.group(1).lower(), "user")
            lines.append(match.group(2))
        else:
            lines.append(line)
    flush()
    return parsed


def _read_zip(data: bytes, source_hash: str) -> tuple[bytes, str]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ImportError("ZIP 文件无法读取") from exc
    with archive:
        members = [item for item in archive.infolist() if not item.is_dir()]
        if len(members) > MAX_ZIP_ENTRIES:
            raise ImportError("ZIP 内文件数量超过上限")
        total = sum(item.file_size for item in members)
        if total > MAX_ZIP_BYTES:
            raise ImportError("ZIP 解压后体积超过上限")
        for item in members:
            path = PurePosixPath(item.filename.replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts:
                raise ImportError("ZIP 包含不安全的路径")
            if (item.external_attr >> 16) & 0o170000 == 0o120000:
                raise ImportError("ZIP 包含符号链接，已拒绝")
        candidates = [
            item for item in members
            if PurePosixPath(item.filename).name.lower() in {"conversations.json", "chat.json"}
        ] or [item for item in members if item.filename.lower().endswith(".json")]
        if not candidates:
            raise ImportError("ZIP 中未找到可解析的 JSON 资料")
        return archive.read(candidates[0]), candidates[0].filename


def decode_source(draft: ImportDraft) -> tuple[bytes, str]:
    if draft.encoding == "base64":
        try:
            data = base64.b64decode(draft.content, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ImportError("Base64 内容无效") from exc
    else:
        data = draft.content.encode("utf-8")
    if not data or len(data) > MAX_SOURCE_BYTES:
        raise ImportError("资料大小须在 20 MB 以内")
    return data, _digest(data.hex())


def parse_source(draft: ImportDraft) -> ParsedSource:
    data, source_hash = decode_source(draft)
    filename = draft.filename.lower()
    if filename.endswith(".zip"):
        inner, inner_name = _read_zip(data, source_hash)
        if len(inner) > MAX_SOURCE_BYTES:
            raise ImportError("归档内 JSON 超过 20 MB")
        parsed = _parse_json(inner, _digest(inner.hex()))
        parsed.source_format = "zip"
        parsed.source_hash = source_hash
        parsed.unsupported.insert(0, f"已读取归档内 {inner_name}")
        return parsed
    if filename.endswith(".md") or filename.endswith(".markdown"):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ImportError("Markdown 须为 UTF-8 文本") from exc
        return _parse_markdown(text, source_hash)
    return _parse_json(data, source_hash)


def _jsonl_rows(data: bytes) -> list[dict] | None:
    """Detect newline-delimited JSON: every non-empty line must be a JSON object."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    rows: list[dict] = []
    for line in lines:
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            return None
        if not isinstance(value, dict):
            return None
        rows.append(value)
    return rows


def _message_text(content: object) -> str:
    """Extract text from a message content block list, string or dict."""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        for key in ("text", "content", "value"):
            value = content.get(key)
            if isinstance(value, str):
                return value
        return _parts_text(content)
    if isinstance(content, list):
        chunks: list[str] = []
        for part in content:
            if isinstance(part, str):
                chunks.append(part)
            elif isinstance(part, dict):
                kind = part.get("type")
                if kind in ("input_text", "output_text", "text") or "text" in part:
                    value = part.get("text")
                    if isinstance(value, str):
                        chunks.append(value)
        return "\n".join(chunk for chunk in chunks if chunk)
    return ""


def _parse_codex(rows: list[dict], source_hash: str) -> ParsedSource:
    """Codex CLI rollout: session_meta + response_item(payload.role/content)."""
    session_ids = {
        str(row["payload"].get("session_id") or row["payload"].get("id"))
        for row in rows
        if row.get("type") == "session_meta" and isinstance(row.get("payload"), dict)
    }
    conv = next(iter(session_ids)) if session_ids else "codex"
    parsed = ParsedSource("codex", source_hash, len(session_ids) or 1)
    for row in rows:
        if row.get("type") != "response_item" or not isinstance(row.get("payload"), dict):
            continue
        payload = row["payload"]
        if payload.get("type") != "message":
            continue
        role = str(payload.get("role") or "unknown").lower()
        if role not in ("user", "assistant"):
            # developer/system/tool messages are instructions, not user statements.
            continue
        text = _message_text(payload.get("content"))
        if not text.strip():
            continue
        _check_count(len(parsed.messages) + 1)
        parsed.messages.append(_message(
            conversation=conv,
            message_id=str(payload.get("id")) if payload.get("id") else None,
            parent_id=None,
            role=role,
            content=text,
            occurred_at=_timestamp(row.get("timestamp")),
            branch="current",
            primary=True,
        ))
    return parsed


def _parse_claude(rows: list[dict], source_hash: str) -> ParsedSource:
    """Claude Code transcript: type=user/assistant, message.content, sessionId."""
    sessions = {
        str(row.get("sessionId")) for row in rows if row.get("sessionId")
    }
    parsed = ParsedSource("claude", source_hash, len(sessions) or 1)
    for row in rows:
        if row.get("type") not in ("user", "assistant"):
            continue
        message = row.get("message")
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or row.get("type")).lower()
        if role not in ("user", "assistant"):
            continue
        text = _message_text(message.get("content"))
        if not text.strip():
            continue
        _check_count(len(parsed.messages) + 1)
        parsed.messages.append(_message(
            conversation=str(row.get("sessionId") or "claude"),
            message_id=str(row.get("id")) if row.get("id") else None,
            parent_id=None,
            role=role,
            content=text,
            occurred_at=_timestamp(row.get("timestamp")),
            branch="current",
            primary=True,
        ))
    return parsed


def _parse_workbuddy(rows: list[dict], source_hash: str) -> ParsedSource:
    """WorkBuddy session: type=message, role, content, sessionId."""
    sessions = {
        str(row.get("sessionId")) for row in rows if row.get("sessionId")
    }
    parsed = ParsedSource("workbuddy", source_hash, len(sessions) or 1)
    for row in rows:
        if row.get("type") != "message":
            continue
        role = str(row.get("role") or "unknown").lower()
        if role not in ("user", "assistant"):
            continue
        text = _message_text(row.get("content"))
        if not text.strip():
            continue
        _check_count(len(parsed.messages) + 1)
        parsed.messages.append(_message(
            conversation=str(row.get("sessionId") or "workbuddy"),
            message_id=str(row.get("id")) if row.get("id") else None,
            parent_id=None,
            role=role,
            content=text,
            occurred_at=_timestamp(row.get("timestamp")),
            branch="current",
            primary=True,
        ))
    return parsed


def _parse_jsonl(rows: list[dict], source_hash: str) -> ParsedSource | None:
    """Route an AI transcript by its row shape; None means not a known format."""
    types = {str(row.get("type")) for row in rows}
    if "response_item" in types or "session_meta" in types:
        return _parse_codex(rows, source_hash)
    if types & {"user", "assistant"} and any(
        isinstance(row.get("message"), dict) for row in rows
    ):
        return _parse_claude(rows, source_hash)
    if "message" in types and any(
        str(row.get("role", "")).lower() in ("user", "assistant") for row in rows
    ):
        return _parse_workbuddy(rows, source_hash)
    return None


def _parse_json(data: bytes, source_hash: str) -> ParsedSource:
    rows = _jsonl_rows(data)
    if rows is not None:
        parsed = _parse_jsonl(rows, source_hash)
        if parsed is not None:
            return parsed
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ImportError("JSON 文件无法解析") from exc
    if isinstance(payload, dict) and "conversations" in payload:
        return _parse_chatgpt(payload, source_hash)
    return _parse_generic_messages(payload, source_hash)


def preview(draft: ImportDraft) -> ImportPreview:
    parsed = parse_source(draft)
    times = [item.occurred_at for item in parsed.messages if item.occurred_at]
    return ImportPreview(
        filename=draft.filename,
        format=parsed.source_format,  # type: ignore[arg-type]
        source_hash=parsed.source_hash,
        conversation_count=parsed.conversations,
        message_count=len(parsed.messages),
        user_count=sum(1 for item in parsed.messages if item.role in {"user", "human", "我"}),
        first_at=min(times) if times else None,
        last_at=max(times) if times else None,
        roles=sorted({item.role for item in parsed.messages}),
        branches=sorted({item.branch for item in parsed.messages}),
        unsupported=parsed.unsupported,
        messages=[
            MessagePreview(
                message_id=item.message_id, parent_id=item.parent_id, role=item.role,
                branch=item.branch, occurred_at=item.occurred_at,
                excerpt=item.content[:240], primary_branch=item.primary_branch,
            )
            for item in parsed.messages[:100]
        ],
    )


def batch_view(row: PersonalImportBatch) -> ImportBatchRead:
    return ImportBatchRead(
        id=row.id,
        filename=row.filename,
        source_format=row.source_format,
        source_hash=row.source_hash,
        summary=row.summary,
        created_at=row.created_at,
        deleted_at=row.deleted_at,
    )


def normalize_time(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def list_batches(session: AsyncSession, user_id: str) -> list[ImportBatchRead]:
    result = await session.execute(
        select(PersonalImportBatch)
        .where(PersonalImportBatch.user_id == user_id, PersonalImportBatch.deleted_at.is_(None))
        .order_by(PersonalImportBatch.created_at.desc())
    )
    return [batch_view(row) for row in result.scalars()]


async def commit_source(
    session: AsyncSession,
    user_id: str,
    key: str,
    draft: ImportCommit,
) -> tuple[ImportBatchRead, int, int, list[str]]:
    await check_write_scope(session, user_id)
    parsed = parse_source(draft)
    existing = await session.scalar(
        select(PersonalImportBatch).where(
            PersonalImportBatch.user_id == user_id,
            PersonalImportBatch.request_key == key,
        )
    )
    if existing is not None:
        if existing.deleted_at is not None:
            raise ImportError("该导入批次已撤回")
        if existing.source_hash != parsed.source_hash:
            raise ImportError("本次导入请求已用于其他资料")
        create_proposals = existing.summary.get("create_proposals", draft.create_proposals)
        if create_proposals != draft.create_proposals:
            raise ImportError("本次导入请求已用于其他候选设置")
        from app.services.intelligence import findings as finding_service

        proposals = await finding_service.proposal_ids(
            session, user_id, existing.summary.get("proposal_ids"),
        )
        stored = existing.summary.get("message_count", len(parsed.messages))
        return batch_view(existing), 0, stored, proposals

    from uuid import uuid4

    batch = PersonalImportBatch(
        id=str(uuid4()), user_id=user_id, request_key=key,
        source_hash=parsed.source_hash, filename=draft.filename,
        source_format=parsed.source_format,
        summary={
            "create_proposals": draft.create_proposals,
            "conversation_count": parsed.conversations,
            "message_count": len(parsed.messages),
            "user_count": sum(
                1 for item in parsed.messages if item.role in {"user", "human", "我"}
            ),
            "roles": sorted({item.role for item in parsed.messages}),
            "branches": sorted({item.branch for item in parsed.messages}),
            "unsupported": parsed.unsupported,
        },
        created_at=datetime.now(UTC),
    )
    session.add(batch)
    await session.flush()

    saved = 0
    proposal_ids: list[str] = []
    for offset in range(0, len(parsed.messages), INSERT_BATCH_SIZE):
        rows = [{
            "id": str(uuid4()), "user_id": user_id, "batch_id": batch.id,
            "identity": item.identity, "content_version": item.content_version,
            "message_id": item.message_id, "parent_id": item.parent_id, "role": item.role,
            "branch": item.branch, "occurred_at": item.occurred_at, "content": item.content,
            "primary_branch": item.primary_branch,
        } for item in parsed.messages[offset:offset + INSERT_BATCH_SIZE]]
        inserted = set(await session.scalars(
            dialect_insert(session, PersonalImportMessage).values(rows)
            .on_conflict_do_nothing(index_elements=["user_id", "identity", "content_version"])
            .returning(PersonalImportMessage.id)
        ))
        saved += len(inserted)
        if len(inserted) < len(rows):
            from app.models.personal_profile import PersonalImportMessageSource

            for row in rows:
                if row["id"] in inserted:
                    continue
                existing_message = await session.scalar(
                    select(PersonalImportMessage.id).where(
                        PersonalImportMessage.user_id == user_id,
                        PersonalImportMessage.identity == row["identity"],
                        PersonalImportMessage.content_version == row["content_version"],
                    ).limit(1)
                )
                if existing_message is None:
                    continue
                session.add(PersonalImportMessageSource(
                    id=str(uuid4()), owner_id=user_id,
                    message_id=existing_message, batch_id=batch.id,
                    identity=row["identity"], content_version=row["content_version"],
                    created_at=datetime.now(UTC),
                ))
        if not draft.create_proposals:
            continue
        for row in rows:
            if (
                row["id"] not in inserted or row["role"] not in {"user", "human", "我"}
                or not row["primary_branch"]
            ):
                continue
            from app.services.intelligence import findings as finding_service
            from app.services.intelligence import source_refs as refs

            content = row["content"] or ""
            ref = {
                "kind": "import_item", "source_id": row["id"],
                "source_version": row["content_version"],
                "span_start": 0, "span_end": len(content),
                "span_hash": refs.span_hash(content, 0, len(content)),
                "subject": "self", "role": "support",
                "category": "self_report", "modality": "assertion",
            }
            created = await finding_service.create(
                session, user_id, refs=[ref],
                statement=content[:2000], category="self_report",
                modality="assertion", quality_state="manual",
                effect_key=f"import-proposal:{batch.id}:{row['id']}",
            )
            proposal_ids.append(created["finding_id"])
    batch.summary = {**batch.summary, "proposal_ids": proposal_ids}
    return batch_view(batch), saved, len(parsed.messages) - saved, proposal_ids


async def purge_batches(session: AsyncSession, user_id: str) -> None:
    from app.models.personal_profile import (
        PersonalImportBatch,
        PersonalImportMessage,
        PersonalImportMessageSource,
    )

    batch_ids = select(PersonalImportBatch.id).where(PersonalImportBatch.user_id == user_id)
    await session.execute(
        delete(PersonalImportMessageSource).where(
            PersonalImportMessageSource.owner_id == user_id
        )
    )
    await session.execute(
        delete(PersonalImportMessage).where(PersonalImportMessage.batch_id.in_(batch_ids))
    )
    await session.execute(delete(PersonalImportBatch).where(PersonalImportBatch.user_id == user_id))


async def forget_batch(session: AsyncSession, user_id: str, batch_id: str) -> None:
    """Remove one import batch with effective-source-edge authority (A2).

    Effective ``PersonalImportMessageSource`` edges plus the live physical
    anchor are the sole ownership authority. Order inside one transaction:
    invalidate findings -> remove THIS batch's edges and mark it deleted ->
    recompute remaining effective edges -> delete message bodies only when the
    last effective source is gone. Both deletion orders converge, and a later
    import can never resurrect a message the user permanently withdrew.
    """
    from app.models.personal_profile import PersonalImportMessageSource
    from app.services.intelligence.source_changes import SourceChange, propagate

    await check_write_scope(session, user_id)
    batch = await session.scalar(
        select(PersonalImportBatch).where(
            PersonalImportBatch.id == batch_id,
            PersonalImportBatch.user_id == user_id,
            PersonalImportBatch.deleted_at.is_(None),
        )
    )
    if batch is None:
        raise LookupError("找不到该导入批次")

    # Physical messages anchored in this batch, plus messages linked only via
    # this batch's secondary source edges.
    anchored = list(await session.scalars(
        select(PersonalImportMessage.id).where(PersonalImportMessage.batch_id == batch_id)
    ))
    via_edges = list(await session.scalars(
        select(PersonalImportMessageSource.message_id).where(
            PersonalImportMessageSource.owner_id == user_id,
            PersonalImportMessageSource.batch_id == batch_id,
        )
    ))
    affected_ids = sorted(set(anchored) | set(via_edges))

    # unlink: findings revalidate using exact remaining support, not wholesale
    # withdrawal; the unified contract handles claim/dependency roles.
    # Deleting the whole batch is erase (privacy withdrawal), not a mere unlink:
    # derived Goal/Claim/Finding bodies must be withdrawn, not just re-reviewed.
    await propagate(session, SourceChange(
        owner=user_id, kind="import_batch", source_id=batch_id, change_kind="erase",
        refs=tuple(f"import_item:{sid}" for sid in affected_ids),
        source_prefix=f"import:{batch_id}",
        reason="导入来源已撤回",
    ))

    # Step 1: remove this batch's edges and mark the batch deleted BEFORE
    # computing remaining ownership (the old code computed while edges remained).
    await session.execute(
        delete(PersonalImportMessageSource).where(
            PersonalImportMessageSource.owner_id == user_id,
            PersonalImportMessageSource.batch_id == batch_id,
        )
    )
    batch.deleted_at = datetime.now(UTC)
    await session.flush()

    # Step 2: a message stays if its physical anchor batch is still live OR it
    # still has an effective source edge to a live batch.
    live_batches = select(PersonalImportBatch.id).where(
        PersonalImportBatch.user_id == user_id,
        PersonalImportBatch.deleted_at.is_(None),
    )
    anchored_elsewhere = select(PersonalImportMessage.id).where(
        PersonalImportMessage.id.in_(affected_ids),
        PersonalImportMessage.batch_id.in_(live_batches),
    )
    edge_sourced = select(PersonalImportMessageSource.message_id).where(
        PersonalImportMessageSource.owner_id == user_id,
        PersonalImportMessageSource.message_id.in_(affected_ids),
        PersonalImportMessageSource.batch_id.in_(live_batches),
    )
    still_sourced = set((await session.scalars(anchored_elsewhere)).all()) | set(
        (await session.scalars(edge_sourced)).all()
    )
    to_delete = [sid for sid in affected_ids if sid not in still_sourced]
    if to_delete:
        await session.execute(
            delete(PersonalImportMessage).where(PersonalImportMessage.id.in_(to_delete))
        )
    await scope(session, user_id, PERSONAL_IMPORT_DELETION, bump=True)
    await scope(session, user_id, bump=True)
