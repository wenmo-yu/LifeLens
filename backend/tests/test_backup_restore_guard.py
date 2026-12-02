"""用户发起的恢复必须先预览被删除资料和凭证。"""

import sqlite3

from app.runtime.backup import backup, main, preview_restore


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
        "--database-url", url, "--restore", str(snapshot), "--allow-deleted",
    ]) == 0
    connection = sqlite3.connect(database)
    assert connection.execute(
        "select deleted_at from personal_records where id = 'r1'"
    ).fetchone()[0] is None
    connection.close()
