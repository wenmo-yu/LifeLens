"""Consistent local database backups (M2 leftover: backup/migration drill).

The desktop deployment uses SQLite. Copying the file while the API is writing is
not safe, so backups go through ``VACUUM INTO``, which produces a consistent
snapshot in one statement. ``verify`` then reopens the copy and checks both
integrity and that the Alembic version row survived.

F8 restore rules: schema revision must match unless an explicit migration
rollback is requested; deletion tombstones and account-deletion receipts from
the current database are replayed over the snapshot, tokens from the snapshot
are never restored active (current credential state wins), revoked
authorizations remain revoked, dispatched fees are never rolled back, and the
monotonic data/restore epoch is preserved and advanced.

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

BACKUP_META_TABLE = "_backup_meta"
BACKUP_FORMAT = "lifelens-backup-2"
EPOCH_TABLE = "runtime_epochs"
DATA_EPOCH = "data"
RESTORE_EPOCH = "restore"
REVOCATION_RUN_ERRORS = (
    "inputs_deleted",
    "restored_selection_revoked",
    "restored_authorization_revoked",
    "owner_migration_required",
    "privacy_redacted",
    "revoked",
)


class BackupError(RuntimeError):
    """Backup refused or produced an unusable artifact."""


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _table_names(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute("select name from sqlite_master where type='table'")
        if not row[0].startswith("sqlite_")
    }


def _table_columns(connection: sqlite3.Connection, table: str) -> list[str]:
    return [
        row[1] for row in connection.execute(f"PRAGMA table_info({_quote(table)})")
    ]


def _primary_keys(connection: sqlite3.Connection, table: str) -> list[str]:
    rows = connection.execute(f"PRAGMA table_info({_quote(table)})").fetchall()
    ordered = sorted((row for row in rows if row[5]), key=lambda row: row[5])
    return [row[1] for row in ordered]


def _table_ddl(connection: sqlite3.Connection, table: str) -> str | None:
    row = connection.execute(
        "select sql from sqlite_master where type='table' and name=?", (table,)
    ).fetchone()
    return row[0] if row and row[0] else None


def _row_dicts(
    connection: sqlite3.Connection, table: str, query: str | None = None,
) -> list[dict]:
    cursor = connection.execute(query or f"SELECT * FROM {_quote(table)}")
    columns = [item[0] for item in cursor.description]
    return [dict(zip(columns, row, strict=False)) for row in cursor.fetchall()]


def _upsert_row(connection: sqlite3.Connection, table: str, row: dict) -> None:
    if table not in _table_names(connection):
        return
    destination_columns = set(_table_columns(connection, table))
    columns = [column for column in row if column in destination_columns]
    if not columns:
        return
    primary_keys = _primary_keys(connection, table)
    if not primary_keys and "id" in destination_columns and "id" in row:
        primary_keys = ["id"]
    if primary_keys and all(key in row for key in primary_keys):
        clause = " AND ".join(f"{_quote(key)} = ?" for key in primary_keys)
        connection.execute(
            f"DELETE FROM {_quote(table)} WHERE {clause}",
            tuple(row[key] for key in primary_keys),
        )
    placeholders = ",".join("?" for _ in columns)
    column_sql = ",".join(_quote(column) for column in columns)
    connection.execute(
        f"INSERT INTO {_quote(table)} ({column_sql}) VALUES ({placeholders})",
        tuple(row[column] for column in columns),
    )


def _read_backup_meta(connection: sqlite3.Connection) -> dict[str, str]:
    if BACKUP_META_TABLE not in _table_names(connection):
        return {}
    try:
        rows = connection.execute(
            f"SELECT key, value FROM {_quote(BACKUP_META_TABLE)}"
        ).fetchall()
    except sqlite3.DatabaseError:
        return {}
    return {str(row[0]): "" if row[1] is None else str(row[1]) for row in rows}


def _write_backup_meta(connection: sqlite3.Connection, values: dict) -> None:
    connection.execute(
        f"CREATE TABLE IF NOT EXISTS {_quote(BACKUP_META_TABLE)} "
        "(key TEXT PRIMARY KEY, value TEXT)"
    )
    for key, value in values.items():
        connection.execute(
            f"INSERT OR REPLACE INTO {_quote(BACKUP_META_TABLE)} (key, value) VALUES (?, ?)",
            (key, None if value is None else str(value)),
        )


def _revision(connection: sqlite3.Connection) -> str | None:
    if "alembic_version" not in _table_names(connection):
        return None
    found = connection.execute("select version_num from alembic_version").fetchone()
    return found[0] if found else None


def _read_epoch(connection: sqlite3.Connection, kind: str = DATA_EPOCH) -> int:
    if EPOCH_TABLE not in _table_names(connection):
        return 0
    columns = set(_table_columns(connection, EPOCH_TABLE))
    if not {"kind", "value"} <= columns:
        return 0
    row = connection.execute(
        f"SELECT value FROM {_quote(EPOCH_TABLE)} WHERE kind = ?", (kind,)
    ).fetchone()
    return int(row[0] or 0) if row else 0


def _revoke_snapshot_model_tasks(connection: sqlite3.Connection) -> None:
    """Revoke old authorizations carried by a snapshot (never rewrite fees)."""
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
    if "agent_schedules" in tables:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(agent_schedules)")}
        if "state" in columns:
            # Restored schedules require an explicit user resume; an old
            # schedule must never keep running on a restored authorization.
            connection.execute(
                "UPDATE agent_schedules SET state = 'paused' WHERE state = 'active'"
            )
    if "intelligence_jobs" in tables:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(intelligence_jobs)")
        }
        if "execution_state" in columns:
            connection.execute(
                "UPDATE intelligence_jobs SET execution_state = 'needs_reauthorize' "
                "WHERE execution_state IN ('queued', 'running', 'paused')"
            )
    if "intelligence_units" in tables:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(intelligence_units)")
        }
        if "status" in columns:
            assignments = ["status = 'needs_reauthorize'"]
            if "lease_id" in columns:
                assignments.append("lease_id = NULL")
            if "lease_until" in columns:
                assignments.append("lease_until = NULL")
            connection.execute(
                f"UPDATE intelligence_units SET {', '.join(assignments)} "
                "WHERE status IN ('queued', 'leased')"
            )
    if "agent_runs" in tables:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(agent_runs)")}
        if {"payload", "status", "lease_owner", "lease_until", "error_code"} <= columns:
            connection.execute(
                "UPDATE agent_runs SET status = 'cancelled', lease_owner = NULL, "
                "lease_until = NULL, payload = '{}', error_code = 'restored_selection_revoked' "
                "WHERE status NOT IN ('succeeded', 'failed', 'cancelled') "
                "AND json_extract(payload, '$.personal_selection') IS NOT NULL"
            )
            connection.execute(
                "UPDATE agent_runs SET status = 'cancelled', lease_owner = NULL, "
                "lease_until = NULL, payload = '{}', "
                "error_code = 'restored_authorization_revoked' "
                "WHERE status NOT IN ('succeeded', 'failed', 'cancelled') "
                "AND json_extract(payload, '$.personal_selection') IS NULL"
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
        revision = _revision(snapshot)
        data_epoch = _read_epoch(snapshot, DATA_EPOCH)
        _write_backup_meta(snapshot, {
            "format": BACKUP_FORMAT,
            "schema_revision": revision or "",
            "data_epoch": data_epoch,
            "created_at": datetime.now(UTC).isoformat(),
        })
        snapshot.commit()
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
                if row[0] != BACKUP_META_TABLE
            }
            revision = None
            if "alembic_version" in tables:
                found = connection.execute("select version_num from alembic_version").fetchone()
                revision = found[0] if found else None
            meta = _read_backup_meta(connection)
    except sqlite3.DatabaseError as exc:
        return {"ok": False, "detail": f"not a usable database: {exc}", "path": str(path)}

    return {
        "ok": True,
        "detail": "integrity ok",
        "path": str(path),
        "tables": len(tables),
        "revision": revision,
        "bytes": path.stat().st_size,
        "backup_meta": meta,
    }


def _fingerprint(path: Path) -> str | None:
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _empty_target_state() -> dict:
    return {
        "tables": set(), "ddl": {}, "tokens": None, "receipts": {},
        "tombstones": {}, "scopes": [], "account_deleted": set(),
        "revoked_tasks": [], "revoked_runs": [], "schedule_states": {},
        "job_states": {}, "epochs": {},
    }


def _capture_target_state(connection: sqlite3.Connection) -> dict:
    """Capture irreversible state of the CURRENT database before overwrite."""
    state = _empty_target_state()
    tables = _table_names(connection)
    state["tables"] = tables
    for table in tables:
        state["ddl"][table] = _table_ddl(connection, table)
    if "access_tokens" in tables:
        state["tokens"] = {
            "columns": _table_columns(connection, "access_tokens"),
            "rows": _row_dicts(connection, "access_tokens"),
        }
    for table in ("account_deletion_receipts", "deletion_work"):
        if table in tables:
            state["receipts"][table] = {
                "columns": _table_columns(connection, table),
                "rows": _row_dicts(connection, table),
            }
    for table in sorted(tables):
        if table in (BACKUP_META_TABLE, "run_scopes"):
            continue
        columns = set(_table_columns(connection, table))
        if {"id", "deleted_at"} <= columns:
            rows = _row_dicts(
                connection, table,
                f'SELECT * FROM {_quote(table)} WHERE "deleted_at" IS NOT NULL',
            )
            if rows:
                state["tombstones"][table] = {
                    "columns": _table_columns(connection, table), "rows": rows,
                }
    if "run_scopes" in tables:
        columns = set(_table_columns(connection, "run_scopes"))
        if {"user_id", "key", "generation"} <= columns:
            state["scopes"] = [
                tuple(row) for row in connection.execute(
                    'SELECT "user_id", "key", "generation" FROM "run_scopes"'
                ).fetchall()
            ]
            state["account_deleted"] = {
                row[0] for row in state["scopes"]
                if row[1] == "account_deleted" and int(row[2] or 0) > 0
            }
    if "personal_decision_model_tasks" in tables:
        columns = set(_table_columns(connection, "personal_decision_model_tasks"))
        if {"id", "status"} <= columns:
            state["revoked_tasks"] = _row_dicts(
                connection, "personal_decision_model_tasks",
                'SELECT * FROM "personal_decision_model_tasks" WHERE "status" = \'revoked\'',
            )
    if "agent_runs" in tables:
        columns = set(_table_columns(connection, "agent_runs"))
        if {"id", "status"} <= columns:
            if "error_code" in columns:
                placeholders = ",".join("?" for _ in REVOCATION_RUN_ERRORS)
                query = (
                    'SELECT * FROM "agent_runs" '
                    'WHERE "status" IN (\'cancelled\', \'failed\') '
                    f'AND "error_code" IN ({placeholders})'
                )
                cursor = connection.execute(query, REVOCATION_RUN_ERRORS)
            else:
                cursor = connection.execute(
                    'SELECT * FROM "agent_runs" '
                    'WHERE "status" IN (\'cancelled\', \'failed\')'
                )
            names = [item[0] for item in cursor.description]
            state["revoked_runs"] = [
                dict(zip(names, row, strict=False)) for row in cursor.fetchall()
            ]
    if "agent_schedules" in tables:
        columns = set(_table_columns(connection, "agent_schedules"))
        if {"id", "state"} <= columns:
            state["schedule_states"] = {
                row[0]: row[1] for row in connection.execute(
                    'SELECT "id", "state" FROM "agent_schedules"'
                ).fetchall()
            }
    if "intelligence_jobs" in tables:
        columns = set(_table_columns(connection, "intelligence_jobs"))
        if {"id", "execution_state"} <= columns:
            state["job_states"] = {
                row[0]: row[1] for row in connection.execute(
                    'SELECT "id", "execution_state" FROM "intelligence_jobs"'
                ).fetchall()
            }
    if EPOCH_TABLE in tables:
        columns = set(_table_columns(connection, EPOCH_TABLE))
        if {"kind", "value"} <= columns:
            state["epochs"] = {
                row[0]: int(row[1] or 0) for row in connection.execute(
                    f"SELECT kind, value FROM {_quote(EPOCH_TABLE)}"
                ).fetchall()
            }
    return state


def _preserve_irreversible_state(
    connection: sqlite3.Connection, target_state: dict, source_meta: dict,
) -> None:
    """Replay tombstones/revocations from the current database over the snapshot."""
    _ = source_meta
    tables = _table_names(connection)
    # 1. Tokens: current credential state wins; if the target never had a
    #    token table (blank restore), snapshot tokens are never left active.
    if "access_tokens" in tables:
        if target_state.get("tokens") is not None:
            connection.execute('DELETE FROM "access_tokens"')
            for row in target_state["tokens"]["rows"]:
                _upsert_row(connection, "access_tokens", dict(row))
        else:
            columns = set(_table_columns(connection, "access_tokens"))
            if "active" in columns:
                connection.execute('UPDATE "access_tokens" SET "active" = 0')
            else:
                connection.execute('DELETE FROM "access_tokens"')

    # 2. Account-deletion receipts are tombstones: union current over snapshot.
    for table, captured in (target_state.get("receipts") or {}).items():
        if table in tables:
            for row in captured["rows"]:
                _upsert_row(connection, table, dict(row))

    # 3. Scope generations never decrease; deleted accounts stay purged.
    if target_state.get("scopes") and "run_scopes" in tables:
        columns = set(_table_columns(connection, "run_scopes"))
        if {"user_id", "key", "generation"} <= columns:
            for owner, key, generation in target_state["scopes"]:
                current = connection.execute(
                    'SELECT "generation" FROM "run_scopes" WHERE "user_id" = ? AND "key" = ?',
                    (owner, key),
                ).fetchone()
                if current is None:
                    connection.execute(
                        'INSERT INTO "run_scopes" ("user_id", "key", "generation") '
                        "VALUES (?, ?, ?)",
                        (owner, key, int(generation or 0)),
                    )
                elif int(generation or 0) > int(current[0] or 0):
                    connection.execute(
                        'UPDATE "run_scopes" SET "generation" = ? '
                        'WHERE "user_id" = ? AND "key" = ?',
                        (int(generation), owner, key),
                    )
    deleted_owners = target_state.get("account_deleted") or set()
    if deleted_owners:
        placeholders = ",".join("?" for _ in deleted_owners)
        for table in sorted(tables):
            if table in (
                "run_scopes", "account_deletion_receipts", "deletion_work",
                BACKUP_META_TABLE,
            ):
                continue
            columns = set(_table_columns(connection, table))
            owner_column = next(
                (name for name in ("user_id", "owner_id") if name in columns), None,
            )
            if owner_column is None:
                continue
            connection.execute(
                f"DELETE FROM {_quote(table)} WHERE {_quote(owner_column)} "
                f"IN ({placeholders})",
                tuple(deleted_owners),
            )

    # 4. Soft-deletion tombstones win over live snapshot copies.
    for table, captured in (target_state.get("tombstones") or {}).items():
        if table not in tables:
            ddl = (target_state.get("ddl") or {}).get(table)
            if not ddl:
                continue
            connection.execute(ddl)
            tables.add(table)
        for row in captured["rows"]:
            _upsert_row(connection, table, dict(row))

    # 5. Revoked model tasks stay revoked and body-free.
    if "personal_decision_model_tasks" in tables:
        for row in target_state.get("revoked_tasks") or []:
            stored = dict(row)
            authorization = stored.get("authorization")
            if isinstance(authorization, str) and authorization:
                try:
                    payload = json.loads(authorization)
                except json.JSONDecodeError:
                    payload = None
                if isinstance(payload, dict):
                    for key in ("saved_result", "source_snapshot"):
                        payload.pop(key, None)
                    stored["authorization"] = json.dumps(payload, ensure_ascii=False)
            _upsert_row(connection, "personal_decision_model_tasks", stored)

    # 6. Agent runs cancelled/failed for privacy/revocation stay terminal.
    if "agent_runs" in tables and target_state.get("revoked_runs"):
        destination_columns = set(_table_columns(connection, "agent_runs"))
        for row in target_state["revoked_runs"]:
            if "id" not in row or "id" not in destination_columns:
                continue
            updates = {
                column: row[column]
                for column in (
                    "status", "error_code", "payload", "lease_owner",
                    "lease_until", "fencing_token",
                )
                if column in row and column in destination_columns
            }
            if not updates:
                continue
            assignments = ", ".join(f"{_quote(column)} = ?" for column in updates)
            connection.execute(
                f'UPDATE "agent_runs" SET {assignments} WHERE "id" = ?',
                (*updates.values(), row["id"]),
            )

    # 7. Schedules paused/disabled in the current DB (or removed there) stay
    #    inactive; restored snapshots never silently reactivate them.
    if "agent_schedules" in tables and "state" in set(
        _table_columns(connection, "agent_schedules")
    ):
        if "agent_schedules" in (target_state.get("tables") or set()):
            target_states = target_state.get("schedule_states") or {}
            for row in _row_dicts(connection, "agent_schedules"):
                identifier = row.get("id")
                wanted = target_states.get(identifier)
                if wanted in ("paused", "disabled"):
                    connection.execute(
                        'UPDATE "agent_schedules" SET "state" = ? WHERE "id" = ?',
                        (wanted, identifier),
                    )
                elif identifier not in target_states:
                    connection.execute(
                        'UPDATE "agent_schedules" SET "state" = \'disabled\' WHERE "id" = ?',
                        (identifier,),
                    )

    # 8. Jobs cancelled/expired/needs-reauthorize in the current DB keep that state.
    if "intelligence_jobs" in tables and "execution_state" in set(
        _table_columns(connection, "intelligence_jobs")
    ):
        for identifier, wanted in (target_state.get("job_states") or {}).items():
            if wanted in ("cancelled", "expired", "needs_reauthorize"):
                connection.execute(
                    'UPDATE "intelligence_jobs" SET "execution_state" = ? WHERE "id" = ?',
                    (wanted, identifier),
                )

    # 9. Epochs never decrease; restore advances both data and restore epochs.
    if EPOCH_TABLE in tables or target_state.get("epochs"):
        if EPOCH_TABLE not in tables:
            connection.execute(
                f'CREATE TABLE IF NOT EXISTS {_quote(EPOCH_TABLE)} '
                '("kind" TEXT PRIMARY KEY, "value" INTEGER NOT NULL, "updated_at" TEXT NOT NULL)'
            )
            tables.add(EPOCH_TABLE)
        now = datetime.now(UTC).isoformat()
        for kind, value in (target_state.get("epochs") or {}).items():
            current = connection.execute(
                f'SELECT "value" FROM {_quote(EPOCH_TABLE)} WHERE "kind" = ?', (kind,)
            ).fetchone()
            if current is None:
                connection.execute(
                    f'INSERT INTO {_quote(EPOCH_TABLE)} ("kind", "value", "updated_at") '
                    "VALUES (?, ?, ?)",
                    (kind, int(value or 0), now),
                )
            elif int(value or 0) > int(current[0] or 0):
                connection.execute(
                    f'UPDATE {_quote(EPOCH_TABLE)} SET "value" = ?, "updated_at" = ? '
                    'WHERE "kind" = ?',
                    (int(value), now, kind),
                )
        if EPOCH_TABLE in _table_names(connection):
            for kind in (DATA_EPOCH, RESTORE_EPOCH):
                current = connection.execute(
                    f'SELECT "value" FROM {_quote(EPOCH_TABLE)} WHERE "kind" = ?', (kind,)
                ).fetchone()
                value = (int(current[0]) if current else 0) + 1
                if current is None:
                    connection.execute(
                        f'INSERT INTO {_quote(EPOCH_TABLE)} ("kind", "value", "updated_at") '
                        "VALUES (?, ?, ?)",
                        (kind, value, now),
                    )
                else:
                    connection.execute(
                        f'UPDATE {_quote(EPOCH_TABLE)} SET "value" = ?, "updated_at" = ? '
                        'WHERE "kind" = ?',
                        (value, now, kind),
                    )

    # 10. Internal metadata stays inside the snapshot format only.
    if BACKUP_META_TABLE in _table_names(connection):
        connection.execute(f"DROP TABLE {_quote(BACKUP_META_TABLE)}")
    connection.commit()


def restore_snapshot(
    database: Path,
    snapshot: Path,
    *,
    migration_rollback: bool = False,
    expected_target_fingerprint: str | None = None,
    allow_epoch_rollback: bool = False,
) -> None:
    """Restore a verified SQLite snapshot before supervised services start.

    A newer target ``data`` epoch means irreversible business facts (privacy
    erasure, account deletion, revocation) happened after the snapshot. Rolling
    that epoch back is refused by default, also for ``migration_rollback``;
    only an explicit maintenance caller may opt in.
    """
    expected = verify(snapshot)
    if not expected["ok"]:
        raise BackupError("Cannot restore an invalid SQLite snapshot")
    # B405：预览与写入之间目标可能变化；写入前必须重检，避免覆盖新资料或旧权限。
    if (expected_target_fingerprint is not None
            and _fingerprint(database) != expected_target_fingerprint):
        raise BackupError("目标数据库在预览后已变化，请重新预览后再恢复")
    target_exists = database.exists()
    target_revision = None
    target_state = _empty_target_state()
    if target_exists:
        with closing(sqlite3.connect(database)) as probe:
            target_revision = _revision(probe)
            target_state = _capture_target_state(probe)
    if (
        not migration_rollback and expected["revision"] and target_revision
        and expected["revision"] != target_revision
    ):
        raise BackupError("快照 schema 版本与目标不一致，禁止降级或错配恢复")
    # Let SQLite replace the pages using its own locking and WAL protocol.
    with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source_meta = _read_backup_meta(source)
        snapshot_epoch = int(
            source_meta.get("data_epoch") or _read_epoch(source) or 0
        )
        if target_exists:
            with closing(sqlite3.connect(database)) as probe:
                target_epoch = _read_epoch(probe)
                if target_epoch > snapshot_epoch and not allow_epoch_rollback:
                    raise BackupError(
                        "目标 data epoch 晚于快照：禁止回退已擦除或已变更的业务状态"
                    )
                if not migration_rollback:
                    if _disclosure_conflicts(source, probe):
                        raise BackupError("快照会恢复旧的披露权限或丢失待复核状态")
                    if _billing_conflicts(source, probe):
                        raise BackupError("快照会回滚已派发费用，禁止恢复")
        with closing(sqlite3.connect(database)) as destination:
            source.backup(destination)
            _revoke_snapshot_model_tasks(destination)
            _preserve_irreversible_state(destination, target_state, source_meta)
    actual = verify(database)
    if not actual["ok"] or actual["revision"] != expected["revision"]:
        raise BackupError("Restored SQLite database did not pass verification")


SENSITIVE_HINTS = ("token", "credential", "lease", "slot", "schedule", "session", "approval")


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


def _billing_conflicts(source: sqlite3.Connection, target: sqlite3.Connection) -> dict[str, int]:
    """Detect dispatched fees present/newer in target that a restore would rewind."""
    counts: dict[str, int] = {}
    target_tables = _table_names(target)
    source_tables = _table_names(source)
    if "intelligence_attempts" in target_tables:
        target_columns = set(_table_columns(target, "intelligence_attempts"))
        source_columns = (
            set(_table_columns(source, "intelligence_attempts"))
            if "intelligence_attempts" in source_tables else set()
        )
        if {"id", "billing_state"} <= target_columns:
            source_states: dict[str, tuple] = {}
            if {
                "id", "billing_state", "actual_in", "actual_out", "dispatch_state",
            } <= source_columns:
                for row in _row_dicts(source, "intelligence_attempts"):
                    source_states[row["id"]] = (
                        row.get("billing_state"), row.get("actual_in"),
                        row.get("actual_out"), row.get("dispatch_state"),
                    )
            lost = 0
            for row in _row_dicts(target, "intelligence_attempts"):
                if row.get("billing_state") not in ("held", "settled", "unknown"):
                    continue
                key = (
                    row.get("billing_state"), row.get("actual_in"),
                    row.get("actual_out"), row.get("dispatch_state"),
                )
                if source_states.get(row.get("id")) != key:
                    lost += 1
            if lost:
                counts["intelligence_attempts"] = lost
    if "personal_decision_model_tasks" in target_tables:
        target_columns = set(_table_columns(target, "personal_decision_model_tasks"))
        source_columns = (
            set(_table_columns(source, "personal_decision_model_tasks"))
            if "personal_decision_model_tasks" in source_tables else set()
        )
        if {"id", "usage"} <= target_columns:
            source_usage: dict[str, str] = {}
            if {"id", "usage"} <= source_columns:
                for row in _row_dicts(source, "personal_decision_model_tasks"):
                    source_usage[row["id"]] = str(row.get("usage") or "")
            lost = 0
            for row in _row_dicts(target, "personal_decision_model_tasks"):
                usage = str(row.get("usage") or "")
                if usage in ("", "{}", "null", "None"):
                    continue
                if source_usage.get(row.get("id")) != usage:
                    lost += 1
            if lost:
                counts["model_tasks"] = lost
    return counts


def _authorization_conflicts(
    source: sqlite3.Connection, target: sqlite3.Connection,
) -> dict[str, int]:
    """Detect revoked tokens/authorizations in target that the snapshot would revive."""
    counts: dict[str, int] = {}
    source_tables = _table_names(source)
    target_tables = _table_names(target)
    if "access_tokens" in target_tables:
        target_columns = set(_table_columns(target, "access_tokens"))
        source_columns = (
            set(_table_columns(source, "access_tokens"))
            if "access_tokens" in source_tables else set()
        )
        if {"id", "active"} <= target_columns and {"id", "active"} <= source_columns:
            source_active = {
                row["id"]: bool(row["active"])
                for row in _row_dicts(source, "access_tokens")
            }
            target_rows = _row_dicts(target, "access_tokens")
            target_ids = {row["id"] for row in target_rows}
            conflict = sum(
                1 for row in target_rows
                if not bool(row["active"]) and source_active.get(row["id"]) is True
            )
            conflict += sum(
                1 for identifier, active in source_active.items()
                if active and identifier not in target_ids
            )
            if conflict:
                counts["tokens"] = conflict
    if "personal_decision_model_tasks" in target_tables:
        target_columns = set(_table_columns(target, "personal_decision_model_tasks"))
        source_columns = (
            set(_table_columns(source, "personal_decision_model_tasks"))
            if "personal_decision_model_tasks" in source_tables else set()
        )
        if {"id", "status"} <= target_columns and {"id", "status"} <= source_columns:
            source_status = {
                row["id"]: row.get("status")
                for row in _row_dicts(source, "personal_decision_model_tasks")
            }
            conflict = sum(
                1 for row in _row_dicts(target, "personal_decision_model_tasks")
                if row.get("status") == "revoked"
                and source_status.get(row.get("id")) not in (None, "revoked")
            )
            if conflict:
                counts["model_tasks"] = conflict
    if "personal_review_schedules" in target_tables:
        target_columns = set(_table_columns(target, "personal_review_schedules"))
        source_columns = (
            set(_table_columns(source, "personal_review_schedules"))
            if "personal_review_schedules" in source_tables else set()
        )
        if {"id", "model_grant"} <= target_columns and {"id", "model_grant"} <= source_columns:
            source_grants = {
                row["id"]: row.get("model_grant")
                for row in _row_dicts(source, "personal_review_schedules")
            }
            conflict = sum(
                1 for row in _row_dicts(target, "personal_review_schedules")
                if row.get("model_grant") is None
                and source_grants.get(row.get("id")) is not None
            )
            if conflict:
                counts["review_grants"] = conflict
    if "agent_runs" in target_tables:
        target_columns = set(_table_columns(target, "agent_runs"))
        source_columns = (
            set(_table_columns(source, "agent_runs"))
            if "agent_runs" in source_tables else set()
        )
        if {"id", "status", "error_code"} <= target_columns and {"id", "status"} <= source_columns:
            source_status = {
                row["id"]: row.get("status")
                for row in _row_dicts(source, "agent_runs")
            }
            conflict = sum(
                1 for row in _row_dicts(target, "agent_runs")
                if row.get("status") in ("cancelled", "failed")
                and row.get("error_code") in REVOCATION_RUN_ERRORS
                and source_status.get(row.get("id")) in (
                    "queued", "running", "waiting_confirmation", "interrupted",
                )
            )
            if conflict:
                counts["agent_runs"] = conflict
    if "agent_schedules" in target_tables:
        target_columns = set(_table_columns(target, "agent_schedules"))
        source_columns = (
            set(_table_columns(source, "agent_schedules"))
            if "agent_schedules" in source_tables else set()
        )
        if {"id", "state"} <= target_columns and {"id", "state"} <= source_columns:
            source_states = {
                row["id"]: row.get("state")
                for row in _row_dicts(source, "agent_schedules")
            }
            conflict = sum(
                1 for row in _row_dicts(target, "agent_schedules")
                if row.get("state") in ("paused", "disabled")
                and source_states.get(row.get("id")) == "active"
            )
            if conflict:
                counts["schedules"] = conflict
    if "intelligence_jobs" in target_tables:
        target_columns = set(_table_columns(target, "intelligence_jobs"))
        source_columns = (
            set(_table_columns(source, "intelligence_jobs"))
            if "intelligence_jobs" in source_tables else set()
        )
        if {"id", "execution_state"} <= target_columns and {
            "id", "execution_state"
        } <= source_columns:
            source_states = {
                row["id"]: row.get("execution_state")
                for row in _row_dicts(source, "intelligence_jobs")
            }
            conflict = sum(
                1 for row in _row_dicts(target, "intelligence_jobs")
                if row.get("execution_state") in (
                    "cancelled", "expired", "needs_reauthorize",
                )
                and source_states.get(row.get("id")) in ("queued", "running", "paused")
            )
            if conflict:
                counts["jobs"] = conflict
    return counts


def _account_tombstones(source: sqlite3.Connection, target: sqlite3.Connection) -> int:
    if "run_scopes" not in _table_names(target):
        return 0
    target_columns = set(_table_columns(target, "run_scopes"))
    if not {"user_id", "key", "generation"} <= target_columns:
        return 0
    source_generations: dict[tuple[str, str], int] = {}
    if "run_scopes" in _table_names(source):
        source_columns = set(_table_columns(source, "run_scopes"))
        if {"user_id", "key", "generation"} <= source_columns:
            source_generations = {
                (row[0], row[1]): int(row[2] or 0)
                for row in source.execute(
                    'SELECT "user_id", "key", "generation" FROM "run_scopes"'
                ).fetchall()
            }
    count = 0
    for owner, key, generation in target.execute(
        'SELECT "user_id", "key", "generation" FROM "run_scopes" '
        'WHERE "key" = \'account_deleted\''
    ).fetchall():
        if int(generation or 0) > 0 and int(generation or 0) > source_generations.get(
            (owner, key), 0
        ):
            count += 1
    return count


def preview_restore(snapshot: Path, target: Path | None = None) -> dict:
    """Report what a user-initiated restore would reintroduce or preserve.

    Protected state (deletions, account tombstones, current tokens, revoked
    authorizations, dispatched fees, epochs) is checked so the caller can see
    every conflict; restore itself preserves them instead of rolling them back.
    """
    report = verify(snapshot)
    if not report["ok"]:
        return {
            "ok": False, "detail": report["detail"], "deleted_rows": {}, "sensitive": {},
            "disclosure_conflicts": {}, "billing_conflicts": {},
            "authorization_conflicts": {}, "account_tombstones": 0,
            "schema": {"snapshot_revision": None, "target_revision": None, "compatible": False},
            "data_epoch": {"snapshot": 0, "target": 0, "rollback": False},
        }

    def connect(path: Path, *, read_only: bool = True) -> sqlite3.Connection:
        if read_only:
            return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        return sqlite3.connect(path)

    deleted_rows: dict[str, int] = {}
    sensitive: dict[str, int] = {}
    disclosure_conflicts: dict[str, int] = {}
    billing_conflicts: dict[str, int] = {}
    authorization_conflicts: dict[str, int] = {}
    account_tombstones = 0
    snapshot_revision = report.get("revision")
    target_revision = None
    data_epoch = {"snapshot": 0, "target": 0, "rollback": False}
    target_connection: sqlite3.Connection | None = None
    try:
        with closing(connect(snapshot)) as source:
            source_meta = _read_backup_meta(source)
            snapshot_epoch = int(
                source_meta.get("data_epoch") or _read_epoch(source, DATA_EPOCH) or 0
            )
            if target is not None and target.exists():
                target_connection = connect(target)
                target_revision = _revision(target_connection)
                target_epoch = _read_epoch(target_connection, DATA_EPOCH)
                data_epoch = {
                    "snapshot": snapshot_epoch,
                    "target": target_epoch,
                    "rollback": target_epoch > snapshot_epoch,
                }
                disclosure_conflicts = _disclosure_conflicts(source, target_connection)
                billing_conflicts = _billing_conflicts(source, target_connection)
                authorization_conflicts = _authorization_conflicts(source, target_connection)
                account_tombstones = _account_tombstones(source, target_connection)
            else:
                data_epoch = {
                    "snapshot": snapshot_epoch, "target": 0, "rollback": False,
                }
            snapshot_tables = _table_names(source)
            target_tables = (
                _table_names(target_connection) if target_connection is not None else set()
            )
            for table in sorted(snapshot_tables):
                if table == BACKUP_META_TABLE:
                    continue
                columns = set(_table_columns(source, table))
                if any(hint in table.lower() for hint in SENSITIVE_HINTS):
                    count = source.execute(
                        f'select count(*) from "{table}"'
                    ).fetchone()[0]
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
                if target_connection is None or table not in target_tables:
                    deleted_rows[table] = len(live_ids)
                    continue
                placeholders = ",".join("?" for _ in live_ids)
                revived = target_connection.execute(
                    f'select count(*) from "{table}" where deleted_at is not null '
                    f'and id in ({placeholders})',
                    tuple(live_ids),
                ).fetchone()[0]
                if revived:
                    deleted_rows[table] = revived
    finally:
        if target_connection is not None:
            target_connection.close()

    schema_mismatch = bool(
        snapshot_revision and target_revision and snapshot_revision != target_revision
    )
    schema = {
        "snapshot_revision": snapshot_revision,
        "target_revision": target_revision,
        "compatible": not schema_mismatch,
    }
    reasons = []
    if deleted_rows:
        reasons.append("快照包含目标空间已删除的个人资料")
    if account_tombstones:
        reasons.append("快照包含目标空间已注销账户的资料")
    if sensitive:
        reasons.append("快照包含凭证、会话、租约或调度状态")
    if disclosure_conflicts:
        reasons.append("快照会恢复旧的披露权限或丢失待复核状态")
    if schema_mismatch:
        reasons.append("快照 schema 版本与目标不一致")
    if billing_conflicts:
        reasons.append("快照会回滚已派发费用")
    if authorization_conflicts:
        reasons.append("快照会恢复已撤销的令牌、调度或授权")
    if data_epoch["rollback"]:
        reasons.append("目标 data epoch 晚于快照（禁止回退恢复已擦除的业务状态）")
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
        "billing_conflicts": billing_conflicts,
        "authorization_conflicts": authorization_conflicts,
        "account_tombstones": account_tombstones,
        "schema": schema,
        "data_epoch": data_epoch,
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
                        help="acknowledge deleted/注销 tombstones stay deleted on restore")
    parser.add_argument("--allow-sensitive", action="store_true",
                        help="separately confirm credential tables (current tokens win)")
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
        schema_bad = bool(
            report.get("schema") and not report["schema"].get("compatible", True)
        )
        blocked = (
            schema_bad
            or report.get("disclosure_conflicts")
            or report.get("billing_conflicts")
            or (report.get("data_epoch") or {}).get("rollback")
            or (report.get("deleted_rows") and not args.allow_deleted)
            or (report.get("account_tombstones") and not args.allow_deleted)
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
