"""Consistent local database backups (M2 leftover: backup/migration drill).

The desktop deployment uses SQLite. Copying the file while the API is writing is
not safe, so backups go through ``VACUUM INTO``, which produces a consistent
snapshot in one statement. ``verify`` then reopens the copy and checks both
integrity and that the Alembic version row survived.

PostgreSQL deployments are out of scope on purpose: a half-implemented
``pg_dump`` wrapper that silently produces an unusable dump is worse than a
clear refusal. Use the managed snapshot or ``pg_dump`` there.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path


class BackupError(RuntimeError):
    """Backup refused or produced an unusable artifact."""


def _revoke_snapshot_model_tasks(connection: sqlite3.Connection) -> None:
    tables = _table_names(connection)
    if "personal_decision_model_tasks" in tables:
        connection.execute(
            "UPDATE personal_decision_model_tasks SET status = 'revoked' "
            "WHERE status IN ('ready', 'running', 'admitted')"
        )
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(personal_decision_model_tasks)")
        }
        if "operation" in columns:
            connection.execute(
                "UPDATE personal_decision_model_tasks SET status = 'revoked' "
                "WHERE operation <> 'decision' AND status = 'completed'"
            )
            connection.execute(
                "UPDATE personal_decision_model_tasks SET authorization = "
                "json_remove(authorization, '$.saved_result', '$.source_snapshot') "
                "WHERE operation <> 'decision'"
            )
            connection.execute(
                "DELETE FROM personal_decision_model_tasks "
                "WHERE operation IN ('personal_briefing', 'personal_embedding', 'personal_rerank') "
                "OR (operation = 'plan_options' AND status <> 'applied')"
            )
    if "personal_review_schedules" in tables:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(personal_review_schedules)")
        }
        if "model_grant" in columns:
            connection.execute("UPDATE personal_review_schedules SET model_grant = NULL")
    if "agent_runs" in tables:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(agent_runs)")}
        if {"payload", "status", "lease_owner", "lease_until", "error_code"} <= columns:
            connection.execute(
                "UPDATE agent_runs SET status = 'cancelled', lease_owner = NULL, "
                "lease_until = NULL, payload = '{}', error_code = 'restored_selection_revoked' "
                "WHERE status NOT IN ('succeeded', 'failed', 'cancelled') "
                "AND json_extract(payload, '$.personal_selection') IS NOT NULL"
            )
    connection.commit()


def sqlite_path(database_url: str) -> Path:
    """Extract the file path from a SQLAlchemy SQLite URL."""

    prefix = "sqlite+aiosqlite:///"
    plain = "sqlite:///"
    if database_url.startswith(prefix):
        raw = database_url[len(prefix) :]
    elif database_url.startswith(plain):
        raw = database_url[len(plain) :]
    else:
        raise BackupError(
            "only sqlite URLs are supported locally; use pg_dump or a managed "
            "snapshot for PostgreSQL"
        )
    if raw in {"", ":memory:"}:
        raise BackupError("in-memory databases cannot be backed up")
    return Path(raw)


def backup(database_url: str, out_dir: Path, *, stamp: datetime | None = None) -> Path:
    """Write a consistent copy into ``out_dir`` and return its path."""

    source = sqlite_path(database_url)
    if not source.exists():
        raise BackupError(f"database file not found: {source}")
    out_dir.mkdir(parents=True, exist_ok=True)
    moment = (stamp or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    target = out_dir / f"careerlens-{source.stem}-{moment}.db"
    if target.exists():
        raise BackupError(f"refusing to overwrite existing backup: {target}")

    # VACUUM INTO quotes the target itself, so bind it as a parameter.
    with closing(sqlite3.connect(source)) as connection:
        connection.execute("VACUUM INTO ?", (str(target),))
    with closing(sqlite3.connect(target)) as snapshot:
        _revoke_snapshot_model_tasks(snapshot)
    report = verify(target)
    if not report["ok"]:
        target.unlink(missing_ok=True)
        raise BackupError(f"backup failed verification: {report['detail']}")
    return target


def verify(path: Path) -> dict:
    """Reopen a backup and report integrity plus migration state."""

    if not path.exists():
        return {"ok": False, "detail": "file missing", "path": str(path)}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                return {
                    "ok": False,
                    "detail": f"integrity_check={integrity[0] if integrity else 'none'}",
                    "path": str(path),
                }
            tables = {
                row[0]
                for row in connection.execute(
                    "select name from sqlite_master where type='table'"
                )
            }
            revision = None
            if "alembic_version" in tables:
                found = connection.execute("select version_num from alembic_version").fetchone()
                revision = found[0] if found else None
    except sqlite3.DatabaseError as exc:
        return {"ok": False, "detail": f"not a usable database: {exc}", "path": str(path)}

    return {
        "ok": True,
        "detail": "integrity ok",
        "path": str(path),
        "tables": len(tables),
        "revision": revision,
        "bytes": path.stat().st_size,
    }


def _fingerprint(path: Path) -> str | None:
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def restore_snapshot(
    database: Path,
    snapshot: Path,
    *,
    migration_rollback: bool = False,
    expected_target_fingerprint: str | None = None,
) -> None:
    """Restore a verified SQLite snapshot before supervised services start."""
    expected = verify(snapshot)
    if not expected["ok"]:
        raise BackupError("Cannot restore an invalid SQLite snapshot")
    # B405：预览与写入之间目标可能变化；写入前必须重检，避免覆盖新资料或旧权限。
    if (expected_target_fingerprint is not None
            and _fingerprint(database) != expected_target_fingerprint):
        raise BackupError("目标数据库在预览后已变化，请重新预览后再恢复")
    # Let SQLite replace the pages using its own locking and WAL protocol.
    with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(database)) as destination:
            if not migration_rollback and _disclosure_conflicts(source, destination):
                raise BackupError("快照会恢复旧的披露权限或丢失待复核状态")
            source.backup(destination)
            _revoke_snapshot_model_tasks(destination)
    actual = verify(database)
    if not actual["ok"] or actual["revision"] != expected["revision"]:
        raise BackupError("Restored SQLite database did not pass verification")


SENSITIVE_HINTS = ("token", "credential", "lease", "slot", "schedule", "session", "approval")


def _table_names(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute("select name from sqlite_master where type='table'")
        if not row[0].startswith("sqlite_")
    }


def _claim_disclosure(connection: sqlite3.Connection) -> dict:
    if "personal_claims" not in _table_names(connection):
        return {}
    columns = {row[1] for row in connection.execute("PRAGMA table_info(personal_claims)")}
    if not {"user_id", "id", "revision", "privacy_scope", "deleted_at"} <= columns:
        return {}
    purposes = "allowed_purposes" if "allowed_purposes" in columns else "NULL"
    rows = connection.execute(
        f"SELECT user_id, id, revision, privacy_scope, {purposes} FROM personal_claims "
        "WHERE deleted_at IS NULL"
    )
    claims = {}
    for owner, identifier, revision, privacy, raw in rows:
        uses = json.loads(raw or "null")
        purposes_set = frozenset(uses) if uses is not None else None
        claims[(owner, identifier)] = (revision, privacy, purposes_set)
    return claims


def _pending_receipts(connection: sqlite3.Connection) -> dict:
    if "personal_decision_model_tasks" not in _table_names(connection):
        return {}
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(personal_decision_model_tasks)")
    }
    if not {"operation", "authorization", "user_id"} <= columns:
        return {}
    return {
        (owner, task, item.get("source_item"), item.get("kind"), item.get("id")):
        item.get("source_review_key")
        for owner, task, raw in connection.execute(
            "SELECT user_id, id, authorization FROM personal_decision_model_tasks "
            "WHERE operation = 'interview_extract'"
        )
        for item in json.loads(raw or "{}").get("applied_targets", [])
        if item.get("source_status") == "stale"
    }


def _disclosure_conflicts(source: sqlite3.Connection, target: sqlite3.Connection) -> dict[str, int]:
    incoming = _claim_disclosure(source)
    changed = sum(
        key in incoming and value[0] >= incoming[key][0] and value[1:] != incoming[key][1:]
        for key, value in _claim_disclosure(target).items()
    )
    receipts = _pending_receipts(source)
    lost = sum(
        key not in receipts or receipts[key] != value
        for key, value in _pending_receipts(target).items()
    )
    conflicts = {"claim_uses": changed, "pending_review": lost}
    return {key: count for key, count in conflicts.items() if count}


def preview_restore(snapshot: Path, target: Path | None = None) -> dict:
    """Report what a user-initiated restore would reintroduce.

    Deleted personal facts and active credentials or leases are never restored
    implicitly. The caller must present an explicit confirmation to proceed.
    """
    report = verify(snapshot)
    if not report["ok"]:
        return {"ok": False, "detail": report["detail"], "deleted_rows": {}, "sensitive": {}}

    def connect(path: Path, *, read_only: bool = True) -> sqlite3.Connection:
        if read_only:
            return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        return sqlite3.connect(path)

    deleted_rows: dict[str, int] = {}
    sensitive: dict[str, int] = {}
    disclosure_conflicts: dict[str, int] = {}
    with closing(connect(snapshot)) as source:
        if target is not None and target.exists():
            with closing(connect(target)) as destination:
                disclosure_conflicts = _disclosure_conflicts(source, destination)
        snapshot_tables = _table_names(source)
        for table in sorted(snapshot_tables):
            columns = {
                row[1] for row in source.execute(f'pragma table_info("{table}")')
            }
            if any(hint in table.lower() for hint in SENSITIVE_HINTS):
                count = source.execute(f'select count(*) from "{table}"').fetchone()[0]
                if count:
                    sensitive[table] = count
            if "deleted_at" not in columns or "id" not in columns:
                continue
            live_ids = {
                row[0]
                for row in source.execute(
                    f'select id from "{table}" where deleted_at is null'
                )
            }
            if not live_ids:
                continue
            if target is None or not target.exists():
                deleted_rows[table] = len(live_ids)
                continue
            with closing(connect(target)) as destination:
                if table not in _table_names(destination):
                    deleted_rows[table] = len(live_ids)
                    continue
                placeholders = ",".join("?" for _ in live_ids)
                revived = destination.execute(
                    f'select count(*) from "{table}" where deleted_at is not null '
                    f'and id in ({placeholders})',
                    tuple(live_ids),
                ).fetchone()[0]
            if revived:
                deleted_rows[table] = revived

    reasons = []
    if deleted_rows:
        reasons.append("快照包含目标空间已删除的个人资料")
    if sensitive:
        reasons.append("快照包含凭证、会话、租约或调度状态")
    if disclosure_conflicts:
        reasons.append("快照会恢复旧的披露权限或丢失待复核状态")
    return {
        "ok": not reasons,
        "detail": "preview ok" if not reasons else "；".join(reasons),
        "snapshot": str(snapshot),
        "snapshot_fingerprint": _fingerprint(snapshot),
        "target": str(target) if target else None,
        "target_fingerprint": _fingerprint(target) if target else None,
        "deleted_rows": deleted_rows,
        "sensitive": sensitive,
        "disclosure_conflicts": disclosure_conflicts,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Back up and verify the local database.")
    parser.add_argument("--database-url", default=None, help="SQLAlchemy URL (sqlite only)")
    parser.add_argument("--out", default="backups", help="directory for the snapshot")
    parser.add_argument("--verify", default=None, help="verify an existing backup and exit")
    parser.add_argument("--preview", default=None, help="preview a snapshot before restore")
    parser.add_argument(
        "--restore", default=None, help="restore a snapshot into the target database"
    )
    parser.add_argument("--allow-deleted", action="store_true",
                        help="explicitly confirm reintroduction of deleted personal facts")
    parser.add_argument("--allow-sensitive", action="store_true",
                        help="separately confirm restoring tokens, sessions, leases or schedules")
    args = parser.parse_args(argv)

    if args.verify:
        report = verify(Path(args.verify))
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report["ok"] else 1

    if not args.database_url:
        parser.error("--database-url is required unless --verify is used")
    try:
        target_path = sqlite_path(args.database_url)
    except BackupError as exc:
        print(f"backup refused: {exc}", file=sys.stderr)
        return 2
    if args.preview or args.restore:
        snapshot = Path(args.preview or args.restore)
        report = preview_restore(snapshot, target_path)
        print(json.dumps(report, ensure_ascii=False))
        blocked = (
            report.get("disclosure_conflicts")
            or (report.get("deleted_rows") and not args.allow_deleted)
            or (report.get("sensitive") and not args.allow_sensitive)
        )
        if blocked:
            return 2
        if args.restore:
            try:
                restore_snapshot(
                    target_path, snapshot,
                    expected_target_fingerprint=report["target_fingerprint"],
                )
            except BackupError as exc:
                print(f"restore refused: {exc}", file=sys.stderr)
                return 2
            print(json.dumps(verify(target_path), ensure_ascii=False))
        return 0
    try:
        target = backup(args.database_url, Path(args.out))
    except BackupError as exc:
        print(f"backup refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(verify(target), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
