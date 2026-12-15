"""用户发起的恢复必须先预览被删除资料和凭证。"""

import json
import sqlite3
from contextlib import closing

import pytest

from app.runtime.backup import BackupError, backup, main, preview_restore, restore_snapshot


def make_database(path):
    connection = sqlite3.connect(path)
    connection.execute("create table alembic_version (version_num text)")
    connection.execute("insert into alembic_version values ('9b2c3d4e5f6a')")
    connection.execute("create table personal_records (id text, deleted_at text, body text)")
    connection.execute("insert into personal_records values ('r1', null, 'private body')")
    connection.execute("create table access_tokens (id text)")
    connection.execute("insert into access_tokens values ('token-1')")
    connection.commit()
    connection.close()


def make_blank_database(path):
    connection = sqlite3.connect(path)
    connection.execute("create table alembic_version (version_num text)")
    connection.execute("insert into alembic_version values ('9b2c3d4e5f6a')")
    connection.commit()
    connection.close()


def test_preview_blocks_deleted_facts_and_credentials(tmp_path):
    database = tmp_path / "workspace.db"
    make_database(database)
    snapshot = backup(
        f"sqlite+aiosqlite:///{database.as_posix()}", tmp_path / "backups"
    )

    connection = sqlite3.connect(database)
    connection.execute("update personal_records set deleted_at = '2026-12-02' where id = 'r1'")
    connection.commit()
    connection.close()

    report = preview_restore(snapshot, database)
    assert report["ok"] is False
    assert report["deleted_rows"]["personal_records"] == 1
    assert report["sensitive"]["access_tokens"] == 1

    url = f"sqlite+aiosqlite:///{database.as_posix()}"
    assert main(["--database-url", url, "--restore", str(snapshot)]) == 2
    connection = sqlite3.connect(database)
    assert connection.execute(
        "select deleted_at from personal_records where id = 'r1'"
    ).fetchone()[0] == "2026-12-02"
    connection.close()

    assert main([
        "--database-url", url, "--restore", str(snapshot),
        "--allow-deleted", "--allow-sensitive",
    ]) == 0
    connection = sqlite3.connect(database)
    # F8: acknowledgement allows the restore to proceed, but the current
    # deletion tombstone is replayed and the deleted row never comes back live.
    assert connection.execute(
        "select deleted_at from personal_records where id = 'r1'"
    ).fetchone()[0] == "2026-12-02"
    connection.close()


def test_blank_space_restore_drill_requires_explicit_confirmation(tmp_path):
    source = tmp_path / "source.db"
    make_database(source)
    snapshot = backup(
        f"sqlite+aiosqlite:///{source.as_posix()}", tmp_path / "backups"
    )
    blank = tmp_path / "blank.db"
    make_blank_database(blank)
    url = f"sqlite+aiosqlite:///{blank.as_posix()}"

    report = preview_restore(snapshot, blank)
    assert report["ok"] is False
    assert report["deleted_rows"]["personal_records"] == 1
    assert report["sensitive"]["access_tokens"] == 1
    assert main(["--database-url", url, "--restore", str(snapshot)]) == 2

    connection = sqlite3.connect(blank)
    assert "personal_records" not in {
        row[0] for row in connection.execute("select name from sqlite_master where type='table'")
    }
    connection.close()

    assert main([
        "--database-url", url, "--restore", str(snapshot),
        "--allow-deleted", "--allow-sensitive",
    ]) == 0
    connection = sqlite3.connect(blank)
    assert connection.execute(
        "select body from personal_records where id = 'r1'"
    ).fetchone()[0] == "private body"
    assert connection.execute("select version_num from alembic_version").fetchone() == (
        "9b2c3d4e5f6a",
    )
    connection.close()


def test_restore_preview_marks_deleted_interview(tmp_path):
    database = tmp_path / "interview.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(
            "create table personal_interviews (id text, deleted_at text, answers text)"
        )
        connection.execute(
            "insert into personal_interviews values ('i1', null, 'synthetic answer')"
        )
        connection.commit()
    url = f"sqlite+aiosqlite:///{database.as_posix()}"
    snapshot = backup(url, tmp_path / "interview-backups")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(
            "update personal_interviews set deleted_at = '2026-12-03', answers = '{}'"
        )
        connection.commit()

    assert preview_restore(snapshot, database)["deleted_rows"] == {"personal_interviews": 1}
    assert main(["--database-url", url, "--restore", str(snapshot)]) == 2
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("select answers from personal_interviews").fetchone() == ("{}",)


def test_desktop_snapshots_cannot_restore_ready_model_authorizations(tmp_path):
    source = tmp_path / "source.db"
    make_blank_database(source)
    with closing(sqlite3.connect(source)) as connection:
        connection.execute("create table personal_decision_model_tasks (id text, status text)")
        connection.executemany(
            "insert into personal_decision_model_tasks values (?, ?)",
            [("a", "ready"), ("b", "admitted"), ("c", "completed")],
        )
        connection.commit()

    def states(database):
        with closing(sqlite3.connect(database)) as connection:
            return connection.execute(
                "select status from personal_decision_model_tasks order by id"
            ).fetchall()

    snapshot = backup(f"sqlite:///{source.as_posix()}", tmp_path / "backups")
    assert states(source) == [("ready",), ("admitted",), ("completed",)]
    assert states(snapshot) == [("revoked",), ("revoked",), ("completed",)]
    target = tmp_path / "restored.db"
    restore_snapshot(target, source)
    assert states(target) == states(snapshot)


def test_restore_preserves_disclosure_and_pending_review(tmp_path):
    workspace = tmp_path / "workspace.db"
    make_blank_database(workspace)
    url = f"sqlite:///{workspace.as_posix()}"
    with closing(sqlite3.connect(workspace)) as db:
        db.execute("CREATE TABLE personal_claims (user_id, id, revision, privacy_scope, "
                   "allowed_purposes, deleted_at)")
        db.execute("INSERT INTO personal_claims VALUES ('owner', 'claim', 1, 'personal', ?, NULL)",
                   (json.dumps(["self", "export"]),))
        db.execute("CREATE TABLE personal_decision_model_tasks "
                   "(user_id, id, operation, status, authorization)")
        receipt = {"kind": "goal", "id": "goal", "source_item": "answer"}
        db.execute(
            "INSERT INTO personal_decision_model_tasks VALUES ('owner', 'task', "
            "'interview_extract', 'applied', ?)", (json.dumps({"applied_targets": [receipt]}),),
        )
        db.execute("CREATE TABLE agent_runs "
                   "(id, status, lease_owner, lease_until, payload, error_code)")
        db.execute("INSERT INTO agent_runs VALUES ('private', 'queued', NULL, NULL, ?, NULL)",
                   (json.dumps({"personal_selection": {"claim_ids": ["claim"]}}),))
        db.commit()
    old = backup(url, tmp_path / "old")
    with closing(sqlite3.connect(workspace)) as db:
        db.execute("UPDATE personal_claims SET revision = 2, allowed_purposes = ?",
                   (json.dumps(["self"]),))
        receipt.update(source_status="stale", source_review_key="corrected-answer")
        db.execute(
            "UPDATE personal_decision_model_tasks SET authorization = ?",
            (json.dumps({"applied_targets": [receipt], "saved_result": "old model result"}),),
        )
        db.commit()
    report = preview_restore(old, workspace)
    assert report["disclosure_conflicts"] == {"claim_uses": 1, "pending_review": 1}
    assert main(["--database-url", url, "--restore", str(old), "--allow-deleted"]) == 2
    with pytest.raises(BackupError, match="披露权限"):
        restore_snapshot(workspace, old)

    current = backup(url, tmp_path / "current")
    restored = tmp_path / "restored.db"
    restore_snapshot(restored, current)
    with closing(sqlite3.connect(restored)) as db:
        uses, = db.execute("SELECT allowed_purposes FROM personal_claims").fetchone()
        assert json.loads(uses) == ["self"]
        stored, = db.execute("SELECT authorization FROM personal_decision_model_tasks").fetchone()
        assert json.loads(stored) == {"applied_targets": [receipt]}
        status = db.execute("SELECT status, payload FROM agent_runs").fetchone()
        assert status == ("cancelled", "{}")
