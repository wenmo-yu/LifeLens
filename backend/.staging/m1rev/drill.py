"""Three-path Alembic upgrade drill for the M1 follow-up revision."""
import os
import sqlite3
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = Path(__file__).resolve().parent
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")


def alembic(db: str, target: str) -> None:
    env = dict(os.environ, DATABASE_URL=f"sqlite+aiosqlite:///{db}")
    subprocess.run(
        [PY, "-m", "alembic", "upgrade", target],
        cwd=ROOT, env=env, check=True, stdout=subprocess.DEVNULL,
    )


def inspect(db: str) -> sqlite3.Connection:
    return sqlite3.connect(str(BASE / db))


def cols(c: sqlite3.Connection, table: str, needle: str) -> list[str]:
    return [r[1] for r in c.execute(f"PRAGMA table_info({table})") if needle in r[1]]


def drill(name: str, stamp: str, seed_m1: bool) -> None:
    db = (BASE / f"{name}.db").as_posix()
    path = BASE / f"{name}.db"
    if path.exists():
        path.unlink()
    alembic(db, stamp)
    c = inspect(db)
    c.execute(
        "INSERT INTO personal_records (id,user_id,request_key,recorded_at,revision) "
        "VALUES ('r1','u1','k1','2026-01-01 00:00:00',1)"
    )
    c.execute(
        "INSERT INTO personal_record_versions (record_id,revision,body) "
        "VALUES ('r1',1,'legacy body')"
    )
    if seed_m1:
        c.execute(
            "INSERT INTO intelligence_jobs "
            "(id,user_id,request_key,fingerprint,level,mode,purpose,"
            "target_fingerprint,"
            "target_snapshot,policy,prompt_version,schema_version,"
            "pipeline_version,selection,manifest_hash,deletion_epoch,"
            "execution_state,review_state,billing_state,revision,budget,created_at) VALUES "
            "('j1','u1','jk1','fp','L1','extraction','self','tf','{}','','','','','{}','mh',"
            "0,'queued','none','available',1,0,'2026-01-01 00:00:00')"
        )
        c.execute(
            "INSERT INTO personal_findings "
            "(id,user_id,identity_key,kind,current_revision,status,created_at,updated_at) "
            "VALUES ('f1','u1','idk','atomic',1,'needs_review',"
            "'2026-01-01 00:00:00','2026-01-01 00:00:00')"
        )
    c.commit()
    c.close()
    alembic(db, "head")
    c = inspect(db)
    body = c.execute(
        "SELECT body FROM personal_record_versions WHERE record_id='r1'"
    ).fetchone()[0]
    assert body == "legacy body"
    assert cols(c, "intelligence_jobs", "authorization_fingerprint") == [
        "authorization_fingerprint"
    ]
    assert cols(c, "personal_record_versions", "material_subject") == [
        "material_subject"
    ]
    if seed_m1:
        assert c.execute("SELECT id FROM intelligence_jobs WHERE id='j1'").fetchone()[0] == "j1"
        assert c.execute("SELECT id FROM personal_findings WHERE id='f1'").fetchone()[0] == "f1"
    version = c.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    c.close()
    print(f"{name}: ok, head={version}")


drill("s8", "b6f0a3c8d142", False)
drill("prevm1", "m1a1b2c3d4e5", True)
