"""C1 反例：非空旧库升级后约束/键兼容与重复导入。"""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, select

from app.core.config import get_settings
from app.ingestion.conversations import archive as arc
from app.models.chat_archive import ChatArchiveMessage, ChatArchiveSession
from app.services import chat_archive as chats

ROOT = Path(__file__).resolve().parents[1]

CSV = (
    "conversation_id,title,kind,message_id,sender_id,occurred_at,message_type,text\n"
    "a,会话甲,direct,m1,self,2026-06-20T09:00:00+08:00,text,我更喜欢上午整理结构。\n"
    "b,会话乙,direct,m2,self,2026-06-20T09:05:00+08:00,text,我对天文摄影很感兴趣。\n"
)


def _venv_python() -> str:
    candidate = ROOT / ".venv" / "Scripts" / "python.exe"
    return str(candidate) if candidate.exists() else sys.executable


def _alembic(db_path: Path, target: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db_path.as_posix()}"}
    return subprocess.run(
        [_venv_python(), "-m", "alembic", "upgrade", target],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )


def test_upgraded_db_drops_legacy_source_key_unique(tmp_path: Path):
    """旧迁移的 (job_id, source_key) 约束必须在升级后被移除。"""
    import sqlite3

    db = tmp_path / "legacy.db"
    assert _alembic(db, "c7e2f5a91b34").returncode == 0
    conn = sqlite3.connect(db)
    ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='chat_import_staged_messages'"
    ).fetchone()[0]
    assert "UNIQUE (job_id, source_key)" in ddl.replace("\n", " ")
    assert _alembic(db, "head").returncode == 0
    ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='chat_import_staged_messages'"
    ).fetchone()[0]
    normalized = ddl.replace("\n", " ")
    assert "UNIQUE (job_id, source_key)" not in normalized, (
        "旧 (job_id, source_key) 唯一约束未删除，跨会话相同消息 ID 仍会冲突"
    )
    conn.close()


def test_upgraded_db_allows_same_source_key_across_sessions(tmp_path: Path):
    """同一次导入中，两个会话含相同平台消息 ID 时应能共存。"""
    import sqlite3

    db = tmp_path / "legacy2.db"
    assert _alembic(db, "c7e2f5a91b34").returncode == 0
    assert _alembic(db, "head").returncode == 0
    conn = sqlite3.connect(db)
    now = "2026-06-20T00:00:00+00:00"
    conn.execute(
        "INSERT INTO chat_import_jobs (id,user_id,request_key,account,time_zone,source_hash,"
        "status,filenames,byte_count,message_count,cursor,revision,expires_at,created_at,"
        "updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "job1",
            "u1",
            "rk1",
            "acct",
            "Asia/Shanghai",
            "sha",
            "ready_for_review",
            "[]",
            10,
            2,
            0,
            1,
            now,
            now,
            now,
        ),
    )
    for index, session_key in enumerate(("s1", "s2")):
        conn.execute(
            "INSERT INTO chat_import_staged_messages (id,job_id,user_id,ordinal,session_key,title,"
            "kind,platform,sender,sender_name,occurred_at,message_type,text,stable_id,source_key,"
            "content_hash,format,format_version,locator,imported,scope_key) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"m{index}",
                "job1",
                "u1",
                index,
                session_key,
                "会话",
                "direct",
                "wechat",
                "self",
                "我",
                now,
                "text",
                "同一 ID 不同会话",
                1,
                "same-platform-id",
                "h" + str(index),
                "csv",
                "v1",
                "chat.csv",
                0,
                f"{session_key}:same-platform-id",
            ),
        )
    conn.commit()
    count = conn.execute(
        "SELECT COUNT(*) FROM chat_import_staged_messages WHERE job_id='job1'"
    ).fetchone()[0]
    conn.close()
    assert count == 2, "跨会话相同消息 ID 被旧唯一约束拒绝"


async def test_legacy_session_is_reused_not_duplicated_on_reimport(session_factory, monkeypatch):
    """已导入的旧会话（account_id 为空）在新链路重导时应被认领回填，而非新建。"""
    for key, value in {
        "AUTH_MODE": "required",
        "PERSONAL_WORKSPACE_ENABLED": "true",
        "AUTH_TOKEN_PEPPER": "c1-pepper",
        "AUTH_REGISTRATION_SECRET": "fixture-only",
        "AUTH_REGISTRATION_ENABLED": "true",
        "AI_PROVIDER": "local",
        "AI_BASE_URL": "http://127.0.0.1:9/v1",
        "AI_MODEL": "synthetic-fixture",
    }.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()

    async with session_factory() as db:
        owner = "s8-c1-legacy"
        # 模拟 S7/S8 旧数据：会话甲有旧键、account_id 为空，且已有一条消息
        legacy = ChatArchiveSession(
            id=str(uuid4()),
            user_id=owner,
            account="多会话",
            source_key="cb55eaa6083557e87604690e6762df4a5f47eac00ab43913ef864bdafd339824",
            title="会话甲",
            kind="direct",
            platform="wechat",
            participants={},
            self_sender=None,
            identity_revision=1,
            revision=1,
        )
        db.add(legacy)
        await db.flush()
        db.add(
            ChatArchiveMessage(
                id=str(uuid4()),
                session_id=legacy.id,
                source_key=arc.digest("message", "m1"),
                sender="self",
                sender_name="本人",
                occurred_at=None,
                text="我更喜欢上午整理结构。",
                kind="text",
                stable_id=True,
                content_hash="h1",
                forgotten=False,
            )
        )
        await db.flush()

        job = await chats.create_import_job(
            db,
            owner,
            "多会话",
            "Asia/Shanghai",
            str(uuid4()),
            [("chat.csv", io.BytesIO(CSV.encode()))],
            "导入",
        )
        staged = await chats.staged_page(db, owner, job["id"], 0, 100)
        keys = sorted({item["session_key"] for item in staged["items"]})
        preview = await chats.preview_import_selection(
            db,
            owner,
            job["id"],
            {"sessions": keys, "selves": {key: "self" for key in keys}},
        )
        await chats.commit_import_selection(
            db, owner, job["id"], preview["fingerprint"], str(uuid4())
        )
        total = await db.scalar(select(func.count()).where(ChatArchiveSession.user_id == owner))
        assert total == 2, f"旧会话未被认领，重导产生了重复会话：{total}"
        claimed = await db.get(ChatArchiveSession, legacy.id)
        assert claimed.account_id is not None, "旧会话未回填账号映射"
        # 认领的旧会话里，同一条消息不应因键算法变化而重复插入
        texts = (await db.scalars(
            select(ChatArchiveMessage.text).where(
                ChatArchiveMessage.session_id == legacy.id
            )
        )).all()
        assert len(texts) == 1, f"认领的旧会话出现重复消息：{texts}"
        assert texts[0] == "我更喜欢上午整理结构。"
    get_settings.cache_clear()
