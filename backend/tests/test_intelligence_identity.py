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
