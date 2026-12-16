"""Round-16 regressions: staged chat drafts enforce their TTL on every path.

Independent drafts are identified by job ownership, never by body hash (K03);
expired drafts keep only body-free receipts and are purged by reads, exports
and the scheduler maintenance tick.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.chat_archive import ChatImportJob, ChatImportStagedMessage
from app.runtime.agent.scheduler import AgentScheduler
from app.services import chat_archive as chats

pytestmark = pytest.mark.asyncio

CSV = (
    "conversation_id,title,kind,message_id,sender_id,occurred_at,message_type,text\n"
    "s1,会话甲,direct,m1,self,2026-06-20T09:00:00+08:00,text,我最近在准备转岗。\n"
)


async def _job(db, owner: str) -> dict:
    return await chats.create_import_job(
        db, owner, "wechat", "Asia/Shanghai", str(uuid4()),
        [("chat.csv", io.BytesIO(CSV.encode()))], "导入",
    )


async def _expire(db, job_id: str) -> None:
    row = await db.get(ChatImportJob, job_id, populate_existing=True)
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db.flush()


async def test_staged_page_and_export_enforce_expiry_without_listing_jobs(session_factory):
    async with session_factory() as db:
        owner = "round16-access"
        job = await _job(db, owner)
        staged = await db.scalars(
            select(ChatImportStagedMessage.text)
            .where(ChatImportStagedMessage.job_id == job["id"])
        )
        assert staged.all() == ["我最近在准备转岗。"]

        await _expire(db, job["id"])
        # staged_page used to read bodies without triggering TTL cleanup.
        page = await chats.staged_page(db, owner, job["id"], 0, 100)
        assert page["items"] and all(item["text"] == "" for item in page["items"])
        row = await db.get(ChatImportJob, job["id"], populate_existing=True)
        assert row.status == "expired"
        assert "正文已清理" in (row.error or "")

        exported_job = await _job(db, owner)
        await _expire(db, exported_job["id"])
        exported = await chats.export_archive(db, owner)
        rows = [
            item for item in exported["staged_messages"]
            if item["job_id"] == exported_job["id"]
        ]
        assert rows and all(item["text"] == "" for item in rows)
        assert rows[0]["content_hash"], "body-free receipt metadata must survive"


async def test_scheduler_tick_purges_expired_drafts_across_owners(session_factory):
    owner, other = "round16-scheduler-a", "round16-scheduler-b"
    async with session_factory() as db:
        expired = await _job(db, owner)
        unrelated = await _job(db, owner)
        foreign = await _job(db, other)
        await _expire(db, expired["id"])
        await _expire(db, foreign["id"])
        await db.commit()
        assert (await db.scalars(
            select(ChatImportStagedMessage.text)
            .where(ChatImportStagedMessage.job_id == unrelated["id"])
        )).all() == ["我最近在准备转岗。"]

    scheduler = AgentScheduler(session_factory)
    scheduler.last_staged_purge = 0.0
    try:
        await scheduler.tick()
    finally:
        await scheduler.shutdown()

    async with session_factory() as db:
        async def texts(job_id: str):
            return (await db.scalars(
                select(ChatImportStagedMessage.text)
                .where(ChatImportStagedMessage.job_id == job_id)
            )).all()

        assert await texts(expired["id"]) == [""]
        assert await texts(foreign["id"]) == [""]
        assert await texts(unrelated["id"]) == ["我最近在准备转岗。"]
        assert (await db.get(ChatImportJob, unrelated["id"])).status != "expired"
