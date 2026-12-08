"""C3 反例：统一权限/依赖 gate 覆盖消费者，且按当前版本判定。"""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.services import personal_dependency as dependency
from app.services import personal_profile as profile

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def private_workspace(monkeypatch):
    with monkeypatch.context() as env:
        for key, value in {
            "AUTH_MODE": "required",
            "PERSONAL_WORKSPACE_ENABLED": "true",
            "AUTH_TOKEN_PEPPER": "c3-pepper",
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


def _claim(owner):
    return PersonalClaim(
        id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
        subject_key="s8-c3", kind="preference", privacy_scope="personal",
        allowed_purposes=["self", "planning"], revision=1, created_at=_stamp(),
    )


def _version(claim, revision=1, known_to=None):
    return PersonalClaimVersion(
        claim_id=claim.id, revision=revision, user_id=claim.user_id,
        subject_key=claim.subject_key, value={"text": "我喜欢上午处理复杂事情。"},
        valid_from=None, valid_to=None, date_precision="unknown",
        known_from=_stamp(), known_to=known_to, recorded_at=_stamp(),
        approval_status="confirmed", source_refs=[f"claim:{claim.id}:{revision}"],
        supersedes_id=None, context_excerpt="我喜欢上午处理复杂事情。",
    )


async def test_active_binds_to_current_version(session_factory):
    """旧版本边失效不应永久阻止新版本。"""
    async with session_factory() as db:
        owner = "s8-c3-version"
        await dependency.register(
            db, owner, "chat_insight", "i1", 1, "claim", "c1", 1, "claim_projection"
        )
        await dependency.register(
            db, owner, "chat_insight", "i2", 1, "claim", "c1", 2, "claim_projection"
        )
        await dependency.invalidate(db, owner, "chat_insight", "i1", "旧来源撤回")
        # 当前版本 2 仍应可用
        assert await dependency.active(db, owner, "claim", "c1", child_version=2)
        assert not await dependency.active(db, owner, "claim", "c1", child_version=1)


async def test_selected_claims_honours_dependency_gate(session_factory):
    """助手/规划用的 selected_claims 必须在依赖边失效时拒绝。"""
    async with session_factory() as db:
        owner = "s8-c3-consumer"
        claim = _claim(owner)
        db.add(claim)
        await db.flush()
        db.add(_version(claim))
        await db.flush()
        await dependency.register(
            db, owner, "chat_insight", "i1", 1, "claim", claim.id, 1, "claim_projection"
        )
        await db.flush()
        # 未失效时可正常读取
        got = await profile.selected_claims(db, owner, [claim.id], "planning")
        assert len(got) == 1
        # 来源认知被撤回，claim 状态仍是 confirmed —— gate 必须挡住
        await dependency.invalidate(db, owner, "chat_insight", "i1", "来源撤回")
        await db.flush()
        with pytest.raises(LookupError):
            await profile.selected_claims(db, owner, [claim.id], "planning")
