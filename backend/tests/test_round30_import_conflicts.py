"""Round-30: W20 batch import conflict report is visible to the reviewer."""

from __future__ import annotations

import io
from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.services import chat_archive as chats

pytestmark = pytest.mark.asyncio
OWNER = "round30-import-conflicts"

FIRST = (
    "conversation_id,title,kind,message_id,sender_id,occurred_at,message_type,text\n"
    "d1,单聊甲,direct,m1,self,2026-06-20T09:00:00+08:00,text,第一份原文。\n"
)
SECOND = (
    "conversation_id,title,kind,message_id,sender_id,occurred_at,message_type,text\n"
    "d1,单聊甲,direct,m1,self,2026-06-20T09:00:00+08:00,text,第二份冲突原文。\n"
)


@pytest.fixture(autouse=True)
def private_workspace(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("PERSONAL_WORKSPACE_ENABLED", "true")
        env.setenv("AUTH_TOKEN_PEPPER", "round30-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def test_w20_conflicting_batch_reports_every_item(session_factory):
    async with session_factory() as db:
        job = await chats.create_import_job(
            db, OWNER, "多批次", "Asia/Shanghai", str(uuid4()),
            [("first.csv", io.BytesIO(FIRST.encode())),
             ("second.csv", io.BytesIO(SECOND.encode()))],
            "批量审核",
        )
        conflicts = job["conflict_report"]
        assert conflicts, "冲突批次必须给出逐项报告"
        assert all({"session_key", "source_key", "reason"} <= set(item) for item in conflicts)
        assert all(item["reason"] for item in conflicts)
        assert len({item["source_key"] for item in conflicts}) == len(conflicts)

        staged = await chats.staged_page(db, OWNER, job["id"], 0, 100)
        assert staged["items"], "冲突不能静默丢弃整批暂存"
