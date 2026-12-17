"""Round-10 regressions: F8 restore tombstones, epochs, tokens, fees and schema."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import pytest

from app.runtime.backup import BackupError, backup, main, preview_restore, restore_snapshot


def _db(path, *, revision="rev-1"):
    with closing(sqlite3.connect(path)) as db:
        db.execute("create table alembic_version (version_num text)")
        db.execute("insert into alembic_version values (?)", (revision,))
        db.commit()
    return path


def test_schema_mismatch_is_rejected(tmp_path):
    database = _db(tmp_path / "schema.db", revision="old-schema")
    with closing(sqlite3.connect(database)) as db:
        db.execute(
            "create table personal_records (id text primary key, deleted_at text, body text)"
        )
        db.execute("insert into personal_records values ('r1', null, 'v1')")
        db.commit()
    url = f"sqlite:///{database.as_posix()}"
    snapshot = backup(url, tmp_path / "backups")
    with closing(sqlite3.connect(database)) as db:
        db.execute("update alembic_version set version_num = 'new-schema'")
        db.commit()

    report = preview_restore(snapshot, database)
    assert report["schema"] == {
        "snapshot_revision": "old-schema",
        "target_revision": "new-schema",
        "compatible": False,
    }
    assert report["ok"] is False
    assert main(["--database-url", url, "--restore", str(snapshot),
                 "--allow-deleted", "--allow-sensitive"]) == 2
    with pytest.raises(BackupError, match="schema"):
        restore_snapshot(database, snapshot)
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("select version_num from alembic_version").fetchone()[0] == "new-schema"


def test_data_epoch_is_reported_and_never_rolled_back(tmp_path):
    database = _db(tmp_path / "epoch.db")
    with closing(sqlite3.connect(database)) as db:
        db.execute(
            "create table runtime_epochs (kind text primary key, value int, updated_at text)"
        )
        db.execute(
            "insert into runtime_epochs values ('data', 2, ?)", (datetime.now(UTC).isoformat(),)
        )
        db.execute(
            "create table personal_records (id text primary key, deleted_at text, body text)"
        )
        db.execute("insert into personal_records values ('r1', null, 'snapshot body')")
        db.commit()
    snapshot = backup(f"sqlite:///{database.as_posix()}", tmp_path / "backups")
    assert snapshot.exists()
    with closing(sqlite3.connect(snapshot)) as db:
        meta = dict(db.execute("select key, value from _backup_meta").fetchall())
    assert meta["schema_revision"] == "rev-1"
    assert meta["data_epoch"] == "2"

    with closing(sqlite3.connect(database)) as db:
        db.execute("update runtime_epochs set value = 5 where kind = 'data'")
        db.execute("update personal_records set body = 'newer body'")
        db.commit()
    report = preview_restore(snapshot, database)
    assert report["data_epoch"] == {"snapshot": 2, "target": 5, "rollback": True}

    with pytest.raises(BackupError, match="禁止回退已擦除"):
        restore_snapshot(database, snapshot)
    with closing(sqlite3.connect(database)) as db:
        epochs = dict(db.execute("select kind, value from runtime_epochs").fetchall())
        assert epochs["data"] == 5
        assert "restore" not in epochs
        # The older snapshot must not overwrite the newer body either.
        assert db.execute("select body from personal_records").fetchone()[0] == "newer body"


def test_deleted_tombstone_and_current_tokens_win_on_restore(tmp_path):
    database = _db(tmp_path / "tokens.db")
    with closing(sqlite3.connect(database)) as db:
        db.execute("create table access_tokens (id text primary key, active integer)")
        db.execute("insert into access_tokens values ('t1', 1)")
        db.execute(
            "create table personal_records (id text primary key, deleted_at text, body text)"
        )
        db.execute("insert into personal_records values ('r1', null, 'old body')")
        db.commit()
    url = f"sqlite:///{database.as_posix()}"
    snapshot = backup(url, tmp_path / "backups")
    with closing(sqlite3.connect(database)) as db:
        db.execute("update access_tokens set active = 0 where id = 't1'")
        db.execute("insert into access_tokens values ('t2', 1)")
        db.execute(
            "update personal_records set deleted_at = '2026-12-15', body = '' "
            "where id = 'r1'"
        )
        db.commit()

    report = preview_restore(snapshot, database)
    assert report["authorization_conflicts"] == {"tokens": 1}
    assert report["deleted_rows"] == {"personal_records": 1}

    # Without explicit confirmation the CLI refuses; with both confirmations it
    # proceeds, yet the tombstone and current token state are preserved.
    assert main(["--database-url", url, "--restore", str(snapshot)]) == 2
    assert main([
        "--database-url", url, "--restore", str(snapshot),
        "--allow-deleted", "--allow-sensitive",
    ]) == 0
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("select active from access_tokens where id = 't1'").fetchone()[0] == 0
        assert db.execute("select active from access_tokens where id = 't2'").fetchone()[0] == 1
        assert db.execute(
            "select deleted_at, body from personal_records where id = 'r1'"
        ).fetchone() == ("2026-12-15", "")

    # A blank restore has no current tokens: snapshot tokens are never active.
    blank = tmp_path / "blank.db"
    restore_snapshot(blank, snapshot)
    with closing(sqlite3.connect(blank)) as db:
        assert db.execute("select active from access_tokens where id = 't1'").fetchone()[0] == 0


def test_account_deletion_tombstone_purges_snapshot_and_keeps_receipts(tmp_path):
    database = _db(tmp_path / "account.db")
    with closing(sqlite3.connect(database)) as db:
        db.execute(
            "create table personal_records (id text primary key, user_id text, body text)"
        )
        db.executemany(
            "insert into personal_records values (?, ?, ?)",
            [("r1", "owner-a", "private a"), ("r2", "owner-b", "kept b")],
        )
        db.execute(
            "create table run_scopes (user_id text, key text, generation integer, "
            "primary key (user_id, key))"
        )
        db.execute("insert into run_scopes values ('owner-a', 'deletion', 1)")
        db.execute(
            "create table account_deletion_receipts (id text primary key, subject_hash text)"
        )
        db.execute("insert into account_deletion_receipts values ('old-receipt', 'hash-a')")
        db.commit()
    snapshot = backup(f"sqlite:///{database.as_posix()}", tmp_path / "backups")
    with closing(sqlite3.connect(database)) as db:
        db.execute("delete from personal_records where user_id = 'owner-a'")
        db.execute(
            "update run_scopes set generation = 2 "
            "where user_id = 'owner-a' and key = 'deletion'"
        )
        db.execute("insert into run_scopes values ('owner-a', 'account_deleted', 1)")
        db.execute("insert into account_deletion_receipts values ('new-receipt', 'hash-a')")
        db.commit()

    report = preview_restore(snapshot, database)
    assert report["account_tombstones"] == 1
    assert main(["--database-url", f"sqlite:///{database.as_posix()}",
                 "--restore", str(snapshot)]) == 2
    restore_snapshot(database, snapshot)
    with closing(sqlite3.connect(database)) as db:
        assert db.execute(
            "select count(*) from personal_records where user_id = 'owner-a'"
        ).fetchone()[0] == 0
        assert db.execute(
            "select body from personal_records where id = 'r2'"
        ).fetchone()[0] == "kept b"
        scopes = dict(
            db.execute(
                "select key, generation from run_scopes where user_id = 'owner-a'"
            ).fetchall()
        )
        assert scopes == {"deletion": 2, "account_deleted": 1}
        receipts = {
            row[0] for row in db.execute("select id from account_deletion_receipts")
        }
        assert receipts == {"old-receipt", "new-receipt"}


def test_revoked_authorizations_and_dispatched_fees_do_not_roll_back(tmp_path):
    database = _db(tmp_path / "auth.db")
    with closing(sqlite3.connect(database)) as db:
        db.execute(
            "create table personal_decision_model_tasks "
            "(id text primary key, operation text, status text, authorization text, usage text)"
        )
        db.execute(
            "insert into personal_decision_model_tasks values "
            "('task-1', 'plan_options', 'applied', ?, null)",
            (json.dumps({"saved_result": "model text"}),),
        )
        db.execute("create table agent_schedules (id text primary key, state text)")
        db.execute("insert into agent_schedules values ('schedule-1', 'active')")
        db.execute(
            "create table intelligence_jobs (id text primary key, execution_state text, "
            "billing_state text)"
        )
        db.execute("insert into intelligence_jobs values ('job-1', 'queued', 'available')")
        db.execute(
            "create table intelligence_attempts "
            "(id text primary key, billing_state text, actual_in integer, "
            "actual_out integer, dispatch_state text)"
        )
        db.execute(
            "insert into intelligence_attempts values "
            "('attempt-1', 'held', null, null, 'sent')"
        )
        db.commit()
    snapshot = backup(f"sqlite:///{database.as_posix()}", tmp_path / "backups")
    # Backup itself already neutralizes old authorizations in the snapshot copy.
    with closing(sqlite3.connect(snapshot)) as db:
        task = db.execute(
            "select status, authorization from personal_decision_model_tasks where id = 'task-1'"
        ).fetchone()
        assert "saved_result" not in task[1]
        assert db.execute("select state from agent_schedules").fetchone()[0] == "paused"
        assert db.execute("select execution_state from intelligence_jobs").fetchone()[0] == (
            "needs_reauthorize"
        )

    with closing(sqlite3.connect(database)) as db:
        db.execute(
            "update personal_decision_model_tasks set status = 'revoked' "
            "where id = 'task-1'"
        )
        db.execute("update agent_schedules set state = 'disabled' where id = 'schedule-1'")
        db.execute("update intelligence_jobs set execution_state = 'cancelled' where id = 'job-1'")
        db.execute(
            "update personal_decision_model_tasks set usage = ? where id = 'task-1'",
            ('{"input": 20, "output": 5}',),
        )
        db.execute(
            "update intelligence_attempts set billing_state = 'settled', actual_in = 100, "
            "actual_out = 50 where id = 'attempt-1'"
        )
        db.commit()

    report = preview_restore(snapshot, database)
    assert report["billing_conflicts"] == {
        "intelligence_attempts": 1, "model_tasks": 1,
    }
    assert report["authorization_conflicts"].get("model_tasks") == 1
    assert main(["--database-url", f"sqlite:///{database.as_posix()}",
                 "--restore", str(snapshot), "--allow-deleted", "--allow-sensitive"]) == 2
    with pytest.raises(BackupError, match="已派发费用"):
        restore_snapshot(database, snapshot)
    with closing(sqlite3.connect(database)) as db:
        row = db.execute(
            "select billing_state, actual_in from intelligence_attempts where id = 'attempt-1'"
        ).fetchone()
        assert row == ("settled", 100)


@pytest.mark.asyncio
async def test_source_change_bumps_data_epoch(session_factory):
    from uuid import uuid4

    from app.runtime.epochs import read_epoch
    from app.services import personal_record as records
    from app.services.intelligence.source_changes import SourceChange, propagate

    async with session_factory.begin() as db:
        record = await records.create_record(
            db, "epoch-owner", str(uuid4()), records.RecordInput(body="原始记录"),
        )
        before = await read_epoch(db)
        await propagate(db, SourceChange(
            owner="epoch-owner", kind="record", source_id=str(record.id),
            change_kind="correct", old_version="1", new_version="2",
            refs=(f"record:{record.id}:1",), reason="记录已纠正",
        ))
        assert await read_epoch(db) == before + 1


def test_old_epoch_restore_cannot_revive_forgotten_chat_or_redacted_plan(tmp_path):
    """R01: an older snapshot must not bring back erased business text."""
    database = _db(tmp_path / "erased.db")
    with closing(sqlite3.connect(database)) as db:
        db.execute(
            "create table runtime_epochs (kind text primary key, value int, updated_at text)"
        )
        db.execute(
            "insert into runtime_epochs values ('data', 1, ?)", (datetime.now(UTC).isoformat(),)
        )
        db.execute(
            "create table chat_archive_messages (id text primary key, forgotten int, text text)"
        )
        db.execute(
            "create table personal_plans (id text primary key, actions text)"
        )
        db.execute("insert into chat_archive_messages values ('m1', 0, 'synthetic private text')")
        db.execute("insert into personal_plans values ('p1', 'synthetic private text')")
        db.commit()
    snapshot = backup(f"sqlite:///{database.as_posix()}", tmp_path / "backups")
    with closing(sqlite3.connect(database)) as db:
        db.execute("update runtime_epochs set value = 2 where kind = 'data'")
        db.execute("update chat_archive_messages set forgotten = 1, text = ''")
        db.execute("update personal_plans set actions = 'redacted'")
        db.commit()

    report = preview_restore(snapshot, database)
    assert report["data_epoch"]["rollback"] is True
    assert report["ok"] is False
    with pytest.raises(BackupError, match="禁止回退已擦除"):
        restore_snapshot(database, snapshot)
    # --allow-deleted / --allow-sensitive must not bypass the epoch fence.
    assert main([
        "--database-url", f"sqlite:///{database.as_posix()}",
        "--restore", str(snapshot), "--allow-deleted", "--allow-sensitive",
    ]) == 2
    with closing(sqlite3.connect(database)) as db:
        assert db.execute(
            "select forgotten, text from chat_archive_messages where id = 'm1'"
        ).fetchone() == (1, "")
        plan = db.execute(
            "select actions from personal_plans where id = 'p1'"
        ).fetchone()
        assert plan[0] == "redacted"
        epochs = dict(db.execute("select kind, value from runtime_epochs").fetchall())
        assert epochs["data"] == 2


def test_migration_rollback_does_not_bypass_epoch_fence(tmp_path):
    database = _db(tmp_path / "migration.db")
    with closing(sqlite3.connect(database)) as db:
        db.execute(
            "create table runtime_epochs (kind text primary key, value int, updated_at text)"
        )
        db.execute(
            "insert into runtime_epochs values ('data', 1, ?)", (datetime.now(UTC).isoformat(),)
        )
        db.execute("create table personal_records (id text primary key, body text)")
        db.execute("insert into personal_records values ('r1', 'old body')")
        db.commit()
    snapshot = backup(f"sqlite:///{database.as_posix()}", tmp_path / "backups")
    with closing(sqlite3.connect(database)) as db:
        db.execute("update runtime_epochs set value = 4 where kind = 'data'")
        db.execute("update personal_records set body = 'new body'")
        db.commit()
    with pytest.raises(BackupError, match="禁止回退已擦除"):
        restore_snapshot(database, snapshot, migration_rollback=True)
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("select body from personal_records").fetchone()[0] == "new body"
