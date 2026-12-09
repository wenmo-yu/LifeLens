"""M1 反例：身份绑定修订递增与 A→B→A 幂等（K04）。"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.chat_archive import ChatArchiveSession, ChatParticipantBinding
from app.services import chat_archive as chats

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def private_workspace(monkeypatch):
    with monkeypatch.context() as env:
        for key, value in {
            "AUTH_MODE": "required",
            "PERSONAL_WORKSPACE_ENABLED": "true",
            "AUTH_TOKEN_PEPPER": "id-pepper",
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


def _session(owner):
    return ChatArchiveSession(
        id=str(uuid4()),
        user_id=owner,
        account="id",
        source_key="s1",
        title="s",
        kind="direct",
        platform="wechat",
        participants={},
        self_sender=None,
        identity_revision=1,
        source_generation=1,
        revision=1,
    )


async def test_binding_revision_increments_and_aba_is_idempotent(session_factory):
    """同一 raw_sender 反复确认，修订须递增且唯一约束不冲突。"""
    async with session_factory() as db:
        owner = "s8-k04"
        session = _session(owner)
        db.add(session)
        await db.flush()
        account = chats.SourceAccount(
            id=str(uuid4()),
            user_id=owner,
            platform="wechat",
            account_uuid="acct",
            display_name="id",
            identity_revision=1,
            created_at=datetime.now(UTC),
        )
        first = await chats.upsert_binding(
            db, owner, account, session.source_key, "A", "self", "confirm"
        )
        second = await chats.upsert_binding(
            db, owner, account, session.source_key, "A", "self", "reconfirm"
        )
        assert first.binding_revision == 1
        assert second.binding_revision == 2, "重复确认未递增修订"
        # A→B→A：再确认回 A，应生成 revision 3 而非冲突
        third = await chats.upsert_binding(
            db, owner, account, session.source_key, "A", "self", "aba"
        )
        assert third.binding_revision == 3
        total = await db.scalar(
            select(func.count()).where(
                ChatParticipantBinding.user_id == owner,
                ChatParticipantBinding.raw_sender == "A",
            )
        )
        assert total == 3


async def test_forget_does_not_erase_unrelated_staged_body(session_factory):
    """K03：删除会话 A 的正式消息，不得清空会话 B 中相同正文的暂存草稿。"""
    from app.models.chat_archive import ChatArchiveMessage as Msg
    from app.models.chat_archive import ChatImportStagedMessage

    async with session_factory() as db:
        owner = "s8-k03"
        a = _session(owner)
        a.source_key = "sa"
        b = _session(owner)
        b.source_key = "sb"
        db.add(a)
        db.add(b)
        await db.flush()
        msg = Msg(
            id=str(uuid4()), session_id=a.id, source_key="logical-a", sender="self",
            occurred_at=datetime.now(UTC), text="相同的正文", kind="text", stable_id=True,
            content_hash="same-hash", forgotten=False, source_version="same-hash",
        )
        db.add(msg)
        # 会话 B 中一条未发布的暂存草稿，正文相同、哈希相同
        staged = ChatImportStagedMessage(
            id=str(uuid4()), job_id="job-b", user_id=owner, ordinal=0,
            session_key="sb", title="会话B", kind="direct", platform="wechat",
            message_type="text", text="相同的正文", stable_id=True,
            source_key="m-b", content_hash="same-hash", format="csv",
            format_version="v1", locator="chat.csv:2", imported=False, scope_key="sb:m-b",
        )
        db.add(staged)
        await db.flush()
        await chats._forget_messages(db, owner, [msg.id], tombstone=True)
        await db.flush()
        await db.refresh(staged)
        assert staged.text == "相同的正文", "删除会话 A 消息误删了会话 B 的独立暂存正文"


async def test_commit_clears_all_staged_bodies_including_unselected(session_factory):
    """K02：终态（completed）后所有暂存正文都应清除，含未选中的会话。"""
    import io

    from app.models.chat_archive import ChatImportStagedMessage

    csv = (
        "conversation_id,title,kind,message_id,sender_id,occurred_at,message_type,text\n"
        "a,A,direct,m1,self,2026-06-20T09:00:00+08:00,text,我更喜欢上午学习。\n"
        "b,B,direct,m2,self,2026-06-20T09:05:00+08:00,text,我对天文摄影很感兴趣。\n"
    )
    async with session_factory() as db:
        owner = "s8-k02"
        job = await chats.create_import_job(
            db, owner, "多会话", "Asia/Shanghai", str(uuid4()),
            [("chat.csv", io.BytesIO(csv.encode()))], "导入",
        )
        staged = await chats.staged_page(db, owner, job["id"], 0, 100)
        keys = sorted({item["session_key"] for item in staged["items"]})
        # 只选第一个会话发布，第二个会话不参与
        preview = await chats.preview_import_selection(
            db, owner, job["id"], {"sessions": keys[:1], "selves": {keys[0]: "self"}},
        )
        await chats.commit_import_selection(
            db, owner, job["id"], preview["fingerprint"], str(uuid4())
        )
        bodies = (await db.scalars(
            select(ChatImportStagedMessage.text).where(
                ChatImportStagedMessage.job_id == job["id"]
            )
        )).all()
        assert bodies and all(text == "" for text in bodies), f"终态后仍有暂存正文: {bodies}"


async def test_same_title_legacy_session_not_auto_merged(session_factory):
    """K01：同名但来源键不同的旧会话不得被按标题自动认领合并。"""
    import io


    csv = (
        "conversation_id,title,kind,message_id,sender_id,occurred_at,message_type,text\n"
        "a,会话甲,direct,m1,self,2026-06-20T09:00:00+08:00,text,我更喜欢上午学习。\n"
    )
    async with session_factory() as db:
        owner = "s8-k01"
        # 一个同名但来源键不同的旧会话（A05 同名联系人场景）
        legacy = _session(owner)
        legacy.source_key = "different-legacy-key"
        legacy.title = "会话甲"
        legacy.account_id = None
        db.add(legacy)
        await db.flush()
        job = await chats.create_import_job(
            db, owner, "多会话", "Asia/Shanghai", str(uuid4()),
            [("chat.csv", io.BytesIO(csv.encode()))], "导入",
        )
        staged = await chats.staged_page(db, owner, job["id"], 0, 100)
        keys = sorted({item["session_key"] for item in staged["items"]})
        preview = await chats.preview_import_selection(
            db, owner, job["id"], {"sessions": keys, "selves": {keys[0]: "self"}},
        )
        await chats.commit_import_selection(
            db, owner, job["id"], preview["fingerprint"], str(uuid4())
        )
        # 旧会话保持独立，新会话单独创建，不得按标题合并为一个
        from sqlalchemy import func as fn
        total = await db.scalar(
            select(fn.count()).where(
                __import__("app.models.chat_archive", fromlist=["ChatArchiveSession"])
                .ChatArchiveSession.user_id == owner
            )
        )
        assert total == 2, f"同名旧会话被错误合并：会话总数 {total}"
        await db.refresh(legacy)
        assert legacy.account_id is None, "同名旧会话未被精确来源键匹配却被认领回填"
