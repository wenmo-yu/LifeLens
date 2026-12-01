"""Authorized, versioned workspace text access for the agent gateway."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.agent import AgentSession, AgentToolLedger
from app.models.run import AgentRun
from app.runtime.store import DELETION, read_scope

FILE_TOOLS = frozenset({"read_workspace_file", "write_workspace_file"})
VERSION_PATTERN = re.compile(r"[0-9a-f]{64}")


@dataclass
class BrokerRejected(Exception):
    code: str
    message: str
    persist: bool = False

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True)
class _Policy:
    root: Path
    extensions: frozenset[str]
    max_bytes: int
    fingerprint: str


def _parts(relative: str) -> list[str]:
    value = relative.strip()
    parts = value.split("/")
    if (
        not value
        or len(value) > 500
        or any(char in value for char in ("\x00", "\\", ":"))
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise BrokerRejected("path_denied", "Expected a clean relative POSIX path")
    return parts


def _inside(root: Path, parts: list[str]) -> Path:
    candidate = root
    for part in parts:
        candidate /= part
        try:
            metadata = candidate.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(metadata.st_mode) or (
            getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise BrokerRejected("path_denied", "Workspace paths cannot use links or junctions")
    if not candidate.resolve(strict=False).is_relative_to(root):
        raise BrokerRejected("path_denied", "Path escapes the granted workspace")
    return candidate


async def _policy(
    session: AsyncSession, user_id: str, session_id: str, actor_token_id: str | None,
    *, writing: bool = False,
) -> _Policy:
    settings = get_settings()
    if not settings.agent_workspace_root or not settings.agent_workspace_grants:
        raise BrokerRejected("workspace_not_configured", "No workspace file grants are configured")
    if not actor_token_id:
        raise BrokerRejected("workspace_not_authorized", "Workspace files require an API token")
    workspace_id = await session.scalar(select(AgentSession.workspace_id).where(
        AgentSession.id == session_id,
        AgentSession.user_id == user_id,
        AgentSession.status == "active",
    ))
    root = Path(settings.agent_workspace_root).expanduser().resolve()
    all_roots: dict[tuple[str, str], tuple[Path, bool]] = {}
    for grant in settings.agent_workspace_grants:
        key = (grant.user_id, grant.workspace_id)
        directory = root if grant.directory == "." else _inside(root, _parts(grant.directory))
        if key in all_roots or any(
            directory.is_relative_to(other) or other.is_relative_to(directory)
            for other, _ in all_roots.values()
        ):
            raise BrokerRejected("workspace_not_configured", "Workspace file grants overlap")
        all_roots[key] = (directory, grant.write)
    entry = all_roots.get((user_id, workspace_id))
    if entry is None or (writing and not entry[1]):
        raise BrokerRejected("workspace_not_authorized", "No matching workspace file grant")
    directory, writable = entry
    if not directory.is_dir():
        raise BrokerRejected("workspace_not_configured", "The granted workspace does not exist")
    extensions = frozenset(
        item.strip().lower()
        for item in settings.agent_file_allow_extensions.split(",") if item.strip()
    )
    fingerprint = hashlib.sha256(json.dumps(
        [user_id, workspace_id, str(directory), writable], ensure_ascii=False,
    ).encode()).hexdigest()
    return _Policy(directory, extensions, settings.agent_file_max_bytes, fingerprint)


async def can_use(
    session: AsyncSession, user_id: str, session_id: str, actor_token_id: str | None,
    *, writing: bool,
) -> bool:
    try:
        await _policy(session, user_id, session_id, actor_token_id, writing=writing)
    except (BrokerRejected, OSError, RuntimeError):
        return False
    return True


def _target(policy: _Policy, path: str) -> Path:
    parts = _parts(path)
    suffix = Path(parts[-1]).suffix.lower()
    if policy.extensions and suffix not in policy.extensions:
        raise BrokerRejected("extension_denied", "File extension is not allowed")
    candidate = _inside(policy.root, parts)
    if candidate.exists() and not candidate.is_file():
        raise BrokerRejected("path_denied", "Target must be a regular file")
    return candidate


def _snapshot(path: Path, max_bytes: int) -> bytes | None:
    try:
        # The open handle contributes only bounded bytes to the process.
        with path.open("rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise BrokerRejected("path_denied", "Target must be a regular file")
            data = handle.read(max_bytes + 1)
    except FileNotFoundError:
        return None
    if len(data) > max_bytes:
        raise BrokerRejected("file_too_large", "File exceeds the workspace byte budget")
    return data


def _version(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


async def read_file(
    session: AsyncSession, user_id: str, args: dict[str, Any], context: Any,
) -> dict:
    policy = await _policy(session, user_id, context.session_id, context.actor_token_id)
    relative = str(args.get("path", "")).strip()
    data = _snapshot(_target(policy, relative), policy.max_bytes)
    if data is None:
        raise BrokerRejected("file_not_found", "File does not exist")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BrokerRejected("invalid_encoding", "File is not valid UTF-8") from exc
    return {"path": relative, "content": text, "bytes": len(data), "version": _version(data)}


async def _ledger(session: AsyncSession, context: Any) -> AgentToolLedger | None:
    return await session.scalar(select(AgentToolLedger).where(
        AgentToolLedger.run_id == context.run_id,
        AgentToolLedger.invocation_id == context.invocation_id,
    ).execution_options(populate_existing=True))


def _completed(effect: dict) -> dict:
    return {
        "path": effect["path"],
        "bytes": effect["bytes"],
        "overwritten": effect["before"] is not None,
        "version": effect["after"],
    }


async def _recover(
    session: AsyncSession, prior: AgentToolLedger, policy: _Policy, context: Any,
) -> dict:
    effect = dict(prior.result or {})
    if prior.status == "succeeded":
        return effect
    if prior.status != "pending" or effect.get("fence") == context.fencing_token:
        raise BrokerRejected("needs_review", "This file write has no confirmed outcome")
    # A new fencing token rules out a concurrent apply from the old attempt.
    # Reconcile the observed result. A mismatch is never retried on disk.
    if effect.get("grant") == policy.fingerprint and effect.get("after"):
        try:
            observed = _version(_snapshot(_target(policy, effect["path"]), policy.max_bytes))
        except (BrokerRejected, OSError):
            observed = None
        if observed == effect["after"]:
            prior.status = "succeeded"
            prior.result = _completed(effect)
            await session.flush()
            return dict(prior.result)
    prior.status = "unknown"
    prior.error = "needs_review"
    await session.flush()
    raise BrokerRejected("needs_review", "File contents require review", persist=True)


def _replace(policy: _Policy, relative: str, data: bytes, expected: str | None) -> None:
    path = _target(policy, relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _target(policy, relative)
    parent_identity = path.parent.lstat()
    descriptor, temp_name = tempfile.mkstemp(prefix=".agent-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        current = _target(policy, relative)
        if not os.path.samestat(parent_identity, current.parent.lstat()):
            raise BrokerRejected("path_denied", "The workspace directory changed")
        if _version(_snapshot(current, policy.max_bytes)) != expected:
            raise BrokerRejected("file_version_conflict", "File changed after approval")
        if not os.path.samestat(parent_identity, _target(policy, relative).parent.lstat()):
            raise BrokerRejected("path_denied", "The workspace directory changed")
        if _version(_snapshot(current, policy.max_bytes)) != expected:
            raise BrokerRejected("file_version_conflict", "File changed after approval")
        if expected is None:
            try:
                # Atomic create-if-absent on both supported desktop filesystems.
                if os.name == "nt":
                    os.rename(temp_name, current)
                else:
                    os.link(temp_name, current)
            except FileExistsError as exc:
                raise BrokerRejected("file_version_conflict", "File already exists") from exc
        else:
            os.replace(temp_name, current)
    finally:
        if path.parent.exists() and os.path.samestat(
            parent_identity, path.parent.lstat(),
        ) and os.path.exists(temp_name):
            os.unlink(temp_name)


async def review_effect(
    session: AsyncSession, *, user_id: str, effect_id: str, token_id: str | None,
    confirm: bool | None = None,
) -> dict:
    row = await session.scalar(select(AgentToolLedger).where(
        AgentToolLedger.id == effect_id, AgentToolLedger.user_id == user_id,
        AgentToolLedger.tool == "write_workspace_file", AgentToolLedger.status == "unknown",
    ).with_for_update())
    if row is None:
        raise BrokerRejected("file_not_found", "Pending file effect not found")
    policy = await _policy(session, user_id, row.session_id or "", token_id)
    effect = row.result or {}
    if effect.get("grant") != policy.fingerprint:
        raise BrokerRejected("workspace_not_authorized", "Workspace file grant changed")
    relative = effect["path"]
    data = _snapshot(_target(policy, relative), policy.max_bytes)
    actual = _version(data)
    input_epoch = await session.scalar(select(AgentRun.input_epoch).where(
        AgentRun.id == row.run_id, AgentRun.user_id == user_id,
    ))
    epoch = await read_scope(session, user_id, DELETION)
    redacted = input_epoch is not None and input_epoch < epoch
    content = data.decode("utf-8", errors="replace") if data is not None and not redacted else None
    reviewed = {
        "id": row.id, "run_id": row.run_id, "status": row.status, "path": relative,
        "before_version": effect.get("before"), "expected_version": effect.get("after"),
        "actual_version": actual,
        "content": content,
    }
    if confirm is not None:
        if confirm and (actual is None or actual != effect.get("after")):
            raise BrokerRejected(
                "file_version_conflict", "Current contents do not match the intent",
            )
        row.status = "succeeded" if confirm else "denied"
        row.result = _completed(effect) if confirm else {"path": relative, "abandoned": True}
        row.error = None
        reviewed["status"] = row.status
    return reviewed


async def write_file(
    session: AsyncSession, user_id: str, args: dict[str, Any], context: Any,
) -> dict:
    if context.reauthorize is None or context.fencing_token is None:
        raise BrokerRejected("workspace_not_authorized", "File writes require the live gateway")
    policy = await _policy(
        session, user_id, context.session_id, context.actor_token_id, writing=True,
    )
    prior = await _ledger(session, context)
    if prior is not None:
        return await _recover(session, prior, policy, context)

    expected = args.get("expected_version")
    if "expected_version" not in args or (
        expected is not None and (
            not isinstance(expected, str) or not VERSION_PATTERN.fullmatch(expected)
        )
    ):
        raise BrokerRejected("invalid_args", "Use the file version, or null to create")
    relative = str(args.get("path", "")).strip()
    data = str(args.get("content", "")).encode("utf-8")
    if not data or len(data) > policy.max_bytes:
        raise BrokerRejected("file_too_large", "Content must fit the workspace byte budget")
    if _version(_snapshot(_target(policy, relative), policy.max_bytes)) != expected:
        raise BrokerRejected("file_version_conflict", "File changed after approval")
    effect = {
        "path": relative, "bytes": len(data), "before": expected, "after": _version(data),
        "fence": context.fencing_token, "grant": policy.fingerprint,
    }
    session.add(AgentToolLedger(
        user_id=user_id, session_id=context.session_id, run_id=context.run_id,
        invocation_id=context.invocation_id, tool="write_workspace_file",
        args_digest=context.args_digest, approval_id=context.approval_id,
        status="pending", result=effect,
    ))
    # Persist intent before touching the filesystem. The second transaction
    # obtains the current authority again and holds it through the replace.
    await session.commit()
    await context.reauthorize()
    policy = await _policy(
        session, user_id, context.session_id, context.actor_token_id, writing=True,
    )
    ledger = await _ledger(session, context)
    if ledger is None or ledger.status != "pending" or ledger.result != effect:
        raise BrokerRejected("needs_review", "File write intent changed before execution")
    try:
        if policy.fingerprint != effect["grant"]:
            raise BrokerRejected("workspace_not_authorized", "Workspace file grant changed")
        _replace(policy, relative, data, expected)
    except BrokerRejected as exc:
        ledger.status, ledger.error = "failed", exc.code
        raise BrokerRejected(exc.code, exc.message, persist=True) from exc
    except OSError as exc:
        ledger.status, ledger.error = "unknown", "needs_review"
        raise BrokerRejected(
            "needs_review", "File write outcome requires review", persist=True,
        ) from exc
    ledger.status = "succeeded"
    ledger.result = _completed(effect)
    await session.flush()
    return dict(ledger.result)
