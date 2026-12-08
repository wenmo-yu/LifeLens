"""Read user-provided archives without resolving media paths or remote URLs."""

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import BinaryIO
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

MAX_BYTES = 48 * 1024 * 1024
MAX_ENTRIES = 50
MAX_MESSAGES = 120_000
MAX_TEXT = 12_000
FORMATS = {".json", ".jsonl", ".csv", ".txt", ".md"}
TYPES = {
    0: "text",
    1: "image",
    2: "voice",
    3: "video",
    4: "file",
    5: "emoji",
    7: "link",
    25: "reply",
    26: "forward",
    80: "system",
    81: "system",
}
KINDS = {"text", "image", "voice", "video", "file", "emoji", "link", "reply", "forward", "system"}


class ArchiveError(ValueError):
    pass


@dataclass(slots=True)
class Message:
    key: str
    sender: str | None
    name: str | None
    instant: datetime | None
    kind: str
    text: str
    stable: bool
    locator: str
    external_id: str | None = None
    reply_to: str | None = None
    format: str = ""
    format_version: str = ""


@dataclass(slots=True)
class Conversation:
    key: str
    title: str
    kind: str
    platform: str
    participants: dict[str, str] = field(default_factory=dict)
    messages: list[Message] = field(default_factory=list)


def digest(*fields: object) -> str:
    return hashlib.sha256(
        json.dumps(
            fields,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def size_and_hash(stream: BinaryIO) -> tuple[int, str]:
    sha = hashlib.sha256()
    size = 0
    while data := stream.read(64 * 1024):
        size += len(data)
        if size > MAX_BYTES:
            raise ArchiveError("文件超过单次导入上限")
        sha.update(data)
    stream.seek(0)
    return size, sha.hexdigest()


def label(value: object, limit: int = 200) -> str:
    if type(value) not in (int, str):
        return ""
    result = str(value).strip()
    if "\x00" in result or len(result) > limit:
        raise ArchiveError("标识或名称无效")
    return result


def _datetime(value: object, zone: ZoneInfo) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        if type(value) in (int, float):
            return datetime.fromtimestamp(value, UTC)
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if result.tzinfo is None:
            first, second = result.replace(tzinfo=zone, fold=0), result.replace(tzinfo=zone, fold=1)
            if first.utcoffset() != second.utcoffset():
                return None
            result = first
        return result.astimezone(UTC)
    except (ValueError, OverflowError, OSError):
        return None


def _add(session: Conversation, raw: dict, sha: str, filename: str, index: int, zone: ZoneInfo):
    sender = label(raw.get("sender"))
    name = label(raw.get("name")) or None
    if sender:
        session.participants.setdefault(sender, name or sender)
    identifier = label(raw.get("id"))
    kind = raw.get("kind")
    if type(kind) is int:
        kind = TYPES.get(kind, "unknown")
    if not isinstance(kind, str) or kind not in KINDS:
        kind = "unknown"
    if raw.get("reply") and kind == "text":
        kind = "reply"
    content = raw.get("text")
    text = content if isinstance(content, str) else ""
    if "\x00" in text or len(text) > MAX_TEXT:
        raise ArchiveError("单条消息超过正文上限或含不可读取字符")
    if len(session.messages) >= MAX_MESSAGES:
        raise ArchiveError("消息超过单次导入上限")
    session.messages.append(
        Message(
            digest("message", identifier) if identifier else digest("file-line", sha, index),
            sender or None,
            name,
            _datetime(raw.get("time"), zone),
            kind,
            text,
            bool(identifier),
            f"{filename[:205]}:{index}",
            identifier or None,
            label(raw.get("reply_to") or raw.get("reply")) or None,
            label(raw.get("format"), 32),
            label(raw.get("format_version"), 32),
        )
    )


def _objects(lines):
    for line in lines:
        if line.strip() and not line.lstrip().startswith("#"):
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ArchiveError("JSONL 每行须为聊天对象")
            yield row


def _chatlab(header: dict, rows, sha: str, filename: str, zone: ZoneInfo) -> list[Conversation]:
    meta = header.get("meta")
    version = header.get("chatlab")
    if not isinstance(meta, dict) or not isinstance(version, dict):
        raise ArchiveError("缺少 ChatLab 文件头，请选择可读聊天存档")
    if version.get("version") not in ("0.0.1", "0.0.2"):
        raise ArchiveError("仅支持 ChatLab 0.0.1 和 0.0.2")
    platform = label(meta.get("platform"), 32).lower() or "unknown"
    kind = {"private": "direct", "group": "group"}.get(str(meta.get("type")), "unknown")
    external = label(meta.get("groupId")) if kind == "group" else ""
    if kind == "direct":
        # Verified only when both stable participant IDs are present in the file.
        members = header.get("members", [])
        if (
            isinstance(members, list)
            and len(members) == 2
            and all(isinstance(item, dict) and label(item.get("platformId")) for item in members)
        ):
            external = digest(*sorted(item["platformId"] for item in members))
    session = Conversation(
        digest(platform, kind, external or sha), label(meta.get("name")) or filename, kind, platform
    )
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ArchiveError("会话包含无效的成员或消息对象")
        if row.get("_type") == "member":
            sender = label(row.get("platformId"))
            if sender:
                session.participants[sender] = label(row.get("accountName")) or sender
        elif row.get("_type") in (None, "message"):
            _add(
                session,
                {
                    "id": row.get("platformMessageId"),
                    "sender": row.get("sender"),
                    "name": row.get("accountName"),
                    "time": row.get("timestamp"),
                    "kind": row.get("type"),
                    "text": row.get("content"),
                    "reply": row.get("replyToMessageId"),
                    "format": "chatlab",
                    "format_version": str(version.get("version")),
                },
                sha,
                filename,
                index,
                zone,
            )
        else:
            raise ArchiveError("文件包含无法识别的 ChatLab 行类型")
    if kind == "direct" and not external and len(session.participants) == 2:
        # JSONL and JSON exports of the same direct conversation share the participant key.
        ids = sorted(session.participants)
        session.key = digest(platform, kind, digest(*ids))
    return [session]


def _lifelens(header: dict, rows, sha: str, filename: str, zone: ZoneInfo) -> list[Conversation]:
    if header.get("schema") != "lifelens-conversation-v1":
        raise ArchiveError("不支持的 LifeLens 聊天交换格式版本")
    platform = label(header.get("platform"), 32).lower() or "unknown"
    sessions: dict[str, Conversation] = {}
    participants: dict[str, str] = {}
    total = 0
    for index, row in enumerate(rows, 2):
        kind = row.get("type")
        if kind == "participant":
            sender = label(row.get("id"))
            if not sender:
                raise ArchiveError("参与者缺少稳定 ID")
            participants[sender] = label(row.get("display_name")) or sender
        elif kind == "conversation":
            identifier = label(row.get("id"))
            category = str(row.get("kind"))
            if not identifier or identifier in sessions:
                raise ArchiveError("会话标识缺失或重复")
            sessions[identifier] = Conversation(
                digest(platform, "lifelens", identifier),
                label(row.get("title")) or identifier,
                category if category in ("direct", "group") else "unknown",
                platform,
            )
        elif kind == "message":
            session = sessions.get(label(row.get("conversation_id")))
            if session is None:
                raise ArchiveError("消息须引用前面已声明的会话")
            sender = label(row.get("sender_id"))
            _add(
                session,
                {
                    "id": row.get("id"),
                    "sender": sender,
                    "name": participants.get(sender),
                    "time": row.get("occurred_at"),
                    "kind": row.get("message_type"),
                    "text": row.get("text"),
                    "reply": row.get("reply_to"),
                    "format": "lifelens",
                    "format_version": "v1",
                },
                sha,
                filename,
                index,
                zone,
            )
            total += 1
            if total > MAX_MESSAGES:
                raise ArchiveError("消息超过单次导入上限")
        else:
            raise ArchiveError("聊天交换文件包含不支持的行类型")
    return list(sessions.values())


def _csv(lines, sha: str, filename: str, zone: ZoneInfo) -> list[Conversation]:
    reader = csv.DictReader(lines)
    if not {"conversation_id", "text"} <= set(reader.fieldnames or ()):
        raise ArchiveError("CSV 必须有 conversation_id 和 text 列")
    sessions: dict[str, Conversation] = {}
    for index, row in enumerate(reader, 2):
        identifier = label(row.get("conversation_id"))
        if not identifier:
            raise ArchiveError("CSV 每条消息都需要会话 ID")
        kind = row.get("kind")
        kind = kind if kind in ("direct", "group") else "unknown"
        session = sessions.setdefault(
            identifier,
            Conversation(
                digest("wechat", "csv", identifier),
                label(row.get("title")) or identifier,
                kind,
                "wechat",
            ),
        )
        if session.kind != kind:
            raise ArchiveError("CSV 中同一会话的会话类型不一致")
        _add(
            session,
            {
                "id": row.get("message_id"),
                "sender": row.get("sender_id"),
                "name": row.get("sender_name"),
                "time": row.get("occurred_at"),
                "kind": row.get("message_type") or "text",
                "text": row.get("text"),
                "reply": row.get("reply_to"),
                "format": "csv",
                "format_version": "v1",
            },
            sha,
            filename,
            index,
            zone,
        )
    return list(sessions.values())


TEXT_HEADER = re.compile(r"^\[(\d{4}-\d\d-\d\d[ T][^\]]+)\]\s*([^:：]{1,120})[:：]\s*(.*)$")


def _text(lines, sha: str, filename: str, zone: ZoneInfo, title: str) -> list[Conversation]:
    session = Conversation(digest("wechat", "plain", sha), title, "unknown", "wechat")
    current: dict = {}
    index = 0
    for number, line in enumerate(lines, 1):
        value = line.rstrip("\r\n")
        match = TEXT_HEADER.match(value)
        if match:
            if current:
                _add(session, current, sha, filename, index, zone)
            instant, name, text = match.groups()
            # A display label is a local candidate, never an authoritative platform identity.
            display = name.strip()
            current = {
                "sender": "local:" + digest("local-sender", display),
                "name": display,
                "time": instant,
                "kind": "text",
                "text": text,
                "format": "pasted-text",
                "format_version": "v1",
            }
            index = number
        elif current:
            current["text"] += "\n" + value
        elif value.strip():
            current = {
                "kind": "text", "text": value,
                "format": "pasted-text", "format_version": "v1",
            }
            index = number
        if len(current.get("text", "")) > MAX_TEXT:
            raise ArchiveError("一段文本过长，请分段粘贴或使用结构化存档")
    if current:
        _add(session, current, sha, filename, index, zone)
    return [session]


def parse(filename: str, stream: BinaryIO, zone: ZoneInfo, title: str = "") -> list[Conversation]:
    size, sha = size_and_hash(stream)
    suffix = PurePosixPath(filename).suffix.lower()
    if not size:
        raise ArchiveError("文件为空")
    try:
        if suffix == ".zip":
            return _zip(stream, zone)
        if suffix not in FORMATS:
            raise ArchiveError("请选择 JSON、JSONL、CSV、TXT、MD 或 ZIP 可读存档")
        reader = io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")
        try:
            if suffix == ".json":
                data = json.load(reader)
                if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
                    raise ArchiveError("该文件不是可识别的 ChatLab JSON")
                return _chatlab(data, data["messages"], sha, filename, zone)
            if suffix == ".jsonl":
                objects = iter(_objects(reader))
                header = next(objects, {})
                if header.get("type") == "manifest":
                    return _lifelens(header, objects, sha, filename, zone)
                if header.get("_type") != "header":
                    raise ArchiveError("JSONL 第一行须为 ChatLab header 或 LifeLens manifest")
                return _chatlab(header, objects, sha, filename, zone)
            if suffix == ".csv":
                return _csv(reader, sha, filename, zone)
            return _text(reader, sha, filename, zone, title or filename)
        finally:
            reader.detach()
    except (UnicodeError, json.JSONDecodeError, csv.Error, BadZipFile, RecursionError) as exc:
        raise ArchiveError("存档格式损坏或编码不受支持，请检查 UTF-8 文件") from exc


def _zip(stream: BinaryIO, zone: ZoneInfo) -> list[Conversation]:
    sessions = []
    with ZipFile(stream) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES or sum(item.file_size for item in entries) > MAX_BYTES:
            raise ArchiveError("ZIP 条目数或展开体积超过上限")
        for item in entries:
            name = PurePosixPath(item.filename)
            if (
                name.is_absolute()
                or ".." in name.parts
                or "\\" in item.filename
                or ":" in item.filename
            ):
                raise ArchiveError("ZIP 含不安全的文件路径")
            if item.is_dir() or name.suffix.lower() not in FORMATS:
                continue
            if item.flag_bits & 1:
                raise ArchiveError("ZIP 含加密条目，请选择可读存档")
            with archive.open(item) as entry:
                sessions.extend(parse(name.name, io.BytesIO(entry.read(MAX_BYTES + 1)), zone))
    return sessions
