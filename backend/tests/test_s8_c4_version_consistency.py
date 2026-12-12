"""C4 反例：身份纠错、授权与覆盖绑定同一身份版本状态。"""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.models.chat_archive import ChatAnalysisRun, ChatArchiveMessage, ChatArchiveSession
from app.services import chat_analysis as analysis
from app.services import chat_archive as chats

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def private_workspace(monkeypatch):
    with monkeypatch.context() as env:
        for key, value in {
            "AUTH_MODE": "required",
            "PERSONAL_WORKSPACE_ENABLED": "true",
            "AUTH_TOKEN_PEPPER": "c4-pepper",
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


def _stamp():
    return datetime.now(UTC)


def _session(owner, self_sender="A"):
    return ChatArchiveSession(
        id=str(uuid4()), user_id=owner, account="s8-c4", source_key="s1",
        title="会话", kind="direct", platform="wechat",
        participants={"self": self_sender}, self_sender=self_sender,
        identity_revision=1, source_generation=1, revision=1,
    )


def _message(session, sender, hash_="h"):
    return ChatArchiveMessage(
        id=str(uuid4()), session_id=session.id, source_key=str(uuid4()),
        sender=sender, sender_name=sender, occurred_at=_stamp(),
        text="我更喜欢上午处理复杂事情。", kind="text", stable_id=True,
        content_hash=hash_, forgotten=False, source_version=hash_, subject="self",
    )


async def test_identity_correction_invalidates_former_self(session_factory):
    """把 B 纠正为本人时，原本人 A 产生的认知也必须失效。"""
    async with session_factory() as db:
        owner = "s8-c4-swap"
        session = _session(owner, self_sender="A")
        db.add(session)
        old_self_msg = _message(session, "A", "ha")
        new_self_msg = _message(session, "B", "hb")
        db.add(old_self_msg)
        db.add(new_self_msg)
        await db.flush()
        result = await chats.confirm_participant_binding(
            db, owner, session.id, "B", "self", "纠正本人身份"
        )
        assert result["affected_messages"] == 2, (
            f"身份纠错只影响 {result['affected_messages']} 条，旧本人 A 的消息未失效"
        )


async def test_authorized_binds_identity_generation(session_factory):
    """授权后身份纠错推进 identity_revision，旧授权必须失效。"""
    from app.models.access_token import AccessToken

    async with session_factory() as db:
        owner = "s8-c4-auth"
        session = _session(owner)
        db.add(session)
        now = _stamp()
        token = AccessToken(
            id=str(uuid4()), user_id=owner, name="s8-c4", token_hash="c4-" + str(uuid4()),
            scopes=["manage"], active=True, audience="api", key_version=1,
            expires_at=now.replace(year=now.year + 1), created_at=now,
        )
        db.add(token)
        await db.flush()
        run = ChatAnalysisRun(
            id=str(uuid4()), user_id=owner, token_id=token.id, job_id=None,
            session_id=session.id, request_key=str(uuid4()), fingerprint=str(uuid4()),
            target=analysis._target().model_dump(mode="json"),
            selection={"revision": 1, "identity_revision": 1, "source_generation": 1},
            status="queued", expires_at=now.replace(year=now.year + 1), created_at=now,
            budget=2000, charged=0, prompt_tokens=0, completion_tokens=0,
            unknown_usage=0, shard_count=1,
        )
        db.add(run)
        await db.flush()
        # 纠错前授权应有效（验证 token 本身可用，排除假阳性）
        assert await analysis._authorized(db, run) is not None
        # 身份纠错推进版本，旧授权应失效
        session.identity_revision += 1
        session.source_generation += 1
        await db.flush()
        from app.ingestion.conversations.archive import ArchiveError

        with pytest.raises(ArchiveError):
            await analysis._authorized(db, run)


async def test_covered_ids_rejects_identity_drift(session_factory):
    """增量复用不得跨身份版本：身份纠错后旧覆盖不再被跳过。"""
    from app.ingestion.conversations.archive import digest
    from app.models.chat_archive import ChatAnalysisCoverage

    async with session_factory() as db:
        owner = "s8-c4-coverage"
        session = _session(owner)
        db.add(session)
        msg = _message(session, "A", "ha")
        db.add(msg)
        await db.flush()
        key = digest("cov")
        db.add(ChatAnalysisCoverage(
            id=str(uuid4()), user_id=owner, coverage_key=key, session_id=session.id,
            message_id=msg.id, content_hash="ha", identity_revision=1,
            analysis_type="extract", policy_version=analysis.POLICY,
            model_identity="m", context_hash="c", status="completed",
            run_id=str(uuid4()), shard_id=0, created_at=_stamp(),
            source_generation=1, legacy=False,
        ))
        await db.flush()
        # 同身份版本可复用
        same = await analysis._covered_ids(
            db, owner, session.id, "incremental", "m",
            identity_revision=1, source_generation=1,
        )
        assert msg.id in same
        # 身份纠错后（source_generation=2）不再复用
        drift = await analysis._covered_ids(
            db, owner, session.id, "incremental", "m",
            identity_revision=1, source_generation=2,
        )
        assert msg.id not in drift, "身份版本变化后旧覆盖仍被复用"
