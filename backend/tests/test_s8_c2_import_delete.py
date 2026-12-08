"""C2 反例：导入范围能力补回 + 暂存正文生命周期。"""
from __future__ import annotations

import io
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.chat_archive import (
    ChatArchiveMessage,
    ChatArchiveSession,
    ChatImportStagedMessage,
)
from app.services import chat_archive as chats

pytestmark = pytest.mark.asyncio

MIXED = (
    "conversation_id,title,kind,message_id,sender_id,occurred_at,message_type,text\n"
    "g1,群聊甲,group,m1,self,2026-06-20T09:00:00+08:00,text,我在群里说上午整理。\n"
    "d1,单聊甲,direct,m2,self,2026-06-20T09:05:00+08:00,text,我私下说喜欢夜间阅读。\n"
    "d1,单聊甲,direct,m3,self,2026-06-20T09:06:00+08:00,image,我发了张图。\n"
)


@pytest.fixture(autouse=True)
def private_workspace(monkeypatch):
    with monkeypatch.context() as env:
        for key, value in {
            "AUTH_MODE": "required",
            "PERSONAL_WORKSPACE_ENABLED": "true",
            "AUTH_TOKEN_PEPPER": "c2-pepper",
            "AUTH_REGISTRATION_SECRET": "fixture-only",
            "AUTH_REGISTRATION_ENABLED": "true",
            "AI_PROVIDER": "local",
            "AI_BASE_URL": "http://127.0.0.1:9/v1",
            "AI_MODEL": "synthetic-fixture",
        }.items():
            env.setenv(key, value)
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def _job(db, owner):
    return await chats.create_import_job(
        db, owner, "多来源", "Asia/Shanghai", str(uuid4()),
        [("chat.csv", io.BytesIO(MIXED.encode()))], "导入",
    )


async def test_kinds_and_group_filters_apply(session_factory):
    """kinds / include_groups 必须真正影响选中集合与指纹。"""
    async with session_factory() as db:
        owner = "s8-c2-filters"
        job = await _job(db, owner)
        staged = await chats.staged_page(db, owner, job["id"], 0, 100)
        keys = sorted({item["session_key"] for item in staged["items"]})
        base = {"sessions": keys, "selves": {key: "self" for key in keys}}
        text_only = dict(base, kinds=["text"], include_groups=False)
        text_preview = await chats.preview_import_selection(
            db, owner, job["id"], text_only, persist=False
        )
        # 排除群聊、排除图片 => 只应选中单聊甲的文字消息
        assert text_preview["selected"] == 1, text_preview
        both = dict(base, kinds=["text"], include_groups=True)
        both_preview = await chats.preview_import_selection(
            db, owner, job["id"], both, persist=False
        )
        assert both_preview["selected"] == 2, both_preview
        assert both_preview["fingerprint"] != text_preview["fingerprint"]


async def test_published_staged_text_is_cleared(session_factory):
    """正式发布成功后，暂存正文应清除，只保留回执字段。"""
    async with session_factory() as db:
        owner = "s8-c2-publish"
        job = await _job(db, owner)
        staged = await chats.staged_page(db, owner, job["id"], 0, 100)
        keys = sorted({item["session_key"] for item in staged["items"]})
        preview = await chats.preview_import_selection(
            db, owner, job["id"],
            {"sessions": keys, "selves": {key: "self" for key in keys}, "include_groups": True},
        )
        await chats.commit_import_selection(
            db, owner, job["id"], preview["fingerprint"], str(uuid4())
        )
        remaining = (await db.scalars(
            select(ChatImportStagedMessage.text).where(
                ChatImportStagedMessage.job_id == job["id"]
            )
        )).all()
        assert remaining and all(text == "" for text in remaining), remaining


async def test_forget_clears_staged_copy(session_factory):
    """删除正式消息后，暂存副本正文也不得残留。"""
    async with session_factory() as db:
        owner = "s8-c2-forget"
        job = await _job(db, owner)
        staged = await chats.staged_page(db, owner, job["id"], 0, 100)
        keys = sorted({item["session_key"] for item in staged["items"]})
        preview = await chats.preview_import_selection(
            db, owner, job["id"],
            {"sessions": keys, "selves": {key: "self" for key in keys}, "include_groups": True},
        )
        await chats.commit_import_selection(
            db, owner, job["id"], preview["fingerprint"], str(uuid4())
        )
        msg = (await db.scalars(
            select(ChatArchiveMessage).join(
                ChatArchiveSession, ChatArchiveMessage.session_id == ChatArchiveSession.id
            ).where(ChatArchiveSession.user_id == owner)
        )).first()
        # 找一条确实发布成功的消息
        assert msg is not None
        await chats._forget_messages(db, owner, [msg.id], tombstone=True)
        await db.flush()
        leftovers = (await db.scalars(
            select(func.count()).where(
                ChatImportStagedMessage.job_id == job["id"],
                ChatImportStagedMessage.text != "",
            )
        )).one()
        assert leftovers == 0, f"删除正式消息后暂存仍有 {leftovers} 条正文副本"
