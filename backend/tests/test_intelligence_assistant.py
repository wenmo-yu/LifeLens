"""J4 个性化助手反例（先失败后实现）。

助手读取已确认陈述时，对同一主题的重复发言去重，并把相反/被取代的旧陈述
作为反例单独呈现，而不是只找支持已有观点的证据（规范 §9.1）。
"""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.models.personal_profile import PersonalClaim, PersonalClaimVersion

pytestmark = pytest.mark.asyncio


def _stamp() -> datetime:
    return datetime.now(UTC)


def _claim(owner: str, subject: str) -> PersonalClaim:
    return PersonalClaim(
        id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
        subject_key=subject, kind="preference", privacy_scope="personal",
        allowed_purposes=["self", "planning"], revision=1, created_at=_stamp(),
    )


def _version(
    claim: PersonalClaim, text: str, refs: list[str], supersedes_id: str | None = None
) -> PersonalClaimVersion:
    return PersonalClaimVersion(
        claim_id=claim.id, revision=1, user_id=claim.user_id,
        subject_key=claim.subject_key, value={"text": text},
        valid_from=None, valid_to=None, date_precision="day",
        known_from=_stamp(), known_to=None, recorded_at=_stamp(),
        approval_status="confirmed", source_refs=refs, supersedes_id=supersedes_id,
        context_excerpt=text,
    )


async def test_balanced_context_dedups_and_surfaces_counter(session_factory):
    """同主题重复表述去重；相反陈述作为反例列出，不混作支持。"""
    from app.services import intelligence_assistant as assistant

    async with session_factory() as db:
        owner = "s8-j4-assistant"
        # 同一主题 3 条：2 条重复支持 + 1 条相反
        same_a = _claim(owner, "learning_time")
        same_b = _claim(owner, "learning_time")
        opposite = _claim(owner, "learning_time")
        for claim in (same_a, same_b, opposite):
            db.add(claim)
        db.add(_version(same_a, "我更喜欢上午学习。", ["record:a1"]))
        db.add(_version(same_b, "我更喜欢上午学习。", ["record:a2"]))  # 重复表述
        db.add(_version(
            opposite, "晚上学习更合适。", ["record:b1"], supersedes_id=same_a.id
        ))  # 取代旧陈述
        isolated = _claim(owner, "other_topic")
        db.add(isolated)
        db.add(_version(isolated, "我对天文摄影感兴趣。", ["record:c1"]))
        await db.flush()

        brief = await assistant.balanced_context(
            db, owner, claim_ids=[same_a.id, same_b.id, opposite.id, isolated.id],
            purpose="self",
        )
        topics = {item["topic_key"]: item for item in brief["topics"]}
        learning = topics["learning_time"]
        supports = [s["statement"] for s in learning["support_statements"]]
        counters = [c["statement"] for c in learning["counter_statements"]]
        # 重复表述去重：两条"上午"只保留一个代表，但两个精确来源都合并
        assert supports.count("我更喜欢上午学习。") == 1
        assert "晚上学习更合适。" in supports
        morning = next(
            s for s in learning["support_statements"]
            if s["statement"] == "我更喜欢上午学习。"
        )
        assert set(morning["source_refs"]) == {"record:a1", "record:a2"}
        # 被取代的旧陈述作为反例单独呈现，与当前支持立场分离
        assert "我更喜欢上午学习。" in counters
        assert brief["is_semantic_synthesis"] is False
        assert "other_topic" in topics


async def test_balanced_context_respects_purpose_and_skips_unselected(session_factory):
    """用途不允许的陈述不进入助手上下文；未选中的不读取。"""
    from app.services import intelligence_assistant as assistant

    async with session_factory() as db:
        owner = "s8-j4-purpose"
        allowed = _claim(owner, "allowed")
        denied = _claim(owner, "denied")
        denied.allowed_purposes = []  # 禁止任何用途
        db.add(allowed)
        db.add(denied)
        db.add(_version(allowed, "可用于助手的自述。", ["record:ok"]))
        db.add(_version(denied, "禁止用途的自述。", ["record:no"]))
        unselected = _claim(owner, "unselected")
        db.add(unselected)
        db.add(_version(unselected, "未选中的自述。", ["record:x"]))
        await db.flush()

        brief = await assistant.balanced_context(
            db, owner, claim_ids=[allowed.id, denied.id], purpose="self",
        )
        keys = {item["topic_key"] for item in brief["topics"]}
        assert "allowed" in keys
        assert "denied" not in keys
        assert "unselected" not in keys
