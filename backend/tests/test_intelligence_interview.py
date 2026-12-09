"""J3 证据驱动访谈反例（先失败后实现）。

追问候选由未解决认知驱动（冲突、时效、证据不足、无来源），而不是随机生成
或用户凭空编写；每个候选带主题、触发类型、版本与精确证据引用，回答后进入
统一 Finding 审核而不是直接改写旧结论。
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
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
        allowed_purposes=["self"], revision=1, created_at=_stamp(),
    )


def _version(
    claim: PersonalClaim, text: str, *, refs: list[str] | None = None,
    known_from: datetime | None = None, valid_to=None,
) -> PersonalClaimVersion:
    stamp = known_from or _stamp()
    return PersonalClaimVersion(
        claim_id=claim.id, revision=1, user_id=claim.user_id,
        subject_key=claim.subject_key, value={"text": text},
        valid_from=None, valid_to=valid_to, date_precision="day",
        known_from=stamp, known_to=None, recorded_at=stamp,
        approval_status="confirmed",
        source_refs=refs if refs is not None else [f"record:{uuid4()}:1"],
        supersedes_id=None, context_excerpt=text,
    )


async def test_candidates_driven_by_conflict_stale_and_missing_source(session_factory):
    """冲突、时效旧、无精确来源分别产生带证据的可追溯追问候选。"""
    from app.services import intelligence_interview as interview

    async with session_factory() as db:
        owner = "s8-j3-candidates"
        now = _stamp()
        # 冲突：同一主题两条相反陈述
        a = _claim(owner, "conflict_topic")
        b = _claim(owner, "conflict_topic")
        db.add(a)
        db.add(b)
        db.add(_version(a, "我更喜欢上午学习。", refs=["record:old:1"]))
        db.add(_version(b, "现在晚上学习更合适。", refs=["record:new:1"]))
        # 无来源 + 时间未知
        c = _claim(owner, "no_source_topic")
        db.add(c)
        db.add(_version(c, "我大概喜欢阅读。", refs=[]))
        # 时效旧：已结束的有效期
        d = _claim(owner, "stale_topic")
        db.add(d)
        db.add(_version(
            d, "去年偏好高强度晨跑。", refs=["record:run:1"],
            known_from=now - timedelta(days=400),
        ))
        await db.flush()

        page = await interview.question_candidates(db, owner, limit=20)
        assert page["level"] == "local_aggregation"
        assert page["is_semantic_synthesis"] is False
        by_topic = {}
        for item in page["candidates"]:
            by_topic.setdefault(item["topic_key"], []).append(item)

        conflict = by_topic["conflict_topic"]
        assert any(item["trigger"] == "conflict" for item in conflict)
        assert all(item["evidence_refs"] for item in conflict)
        assert any(item["trigger"] == "no_precise_source" for item in by_topic["no_source_topic"])
        assert any(item["trigger"] == "stale_evidence" for item in by_topic["stale_topic"])
        for item in page["candidates"]:
            assert item["question_version"] == 1
            assert item["question_id"]
            assert item["prompt"]


async def test_candidates_exclude_non_confirmed_and_respect_request_version(session_factory):
    """只为已确认认知生成候选；每个候选绑定当前认知版本，避免旧问题继续骚扰。"""
    from app.services import intelligence_interview as interview

    async with session_factory() as db:
        owner = "s8-j3-scope"
        pending = _claim(owner, "pending_topic")
        db.add(pending)
        db.add(PersonalClaimVersion(
            claim_id=pending.id, revision=1, user_id=owner, subject_key=pending.subject_key,
            value={"text": "待确认。"}, valid_from=None, valid_to=None, date_precision="unknown",
            known_from=_stamp(), known_to=None, recorded_at=_stamp(),
            approval_status="needs_review", source_refs=[], supersedes_id=None,
            context_excerpt="待确认。",
        ))
        confirmed = _claim(owner, "confirmed_topic")
        db.add(confirmed)
        db.add(_version(confirmed, "确认过的自述。", refs=[]))
        await db.flush()

        page = await interview.question_candidates(db, owner, limit=20)
        keys = {item["topic_key"] for item in page["candidates"]}
        assert "pending_topic" not in keys
        confirmed_candidates = [
            item for item in page["candidates"]
            if item["topic_key"] == "confirmed_topic"
        ]
        assert confirmed_candidates
        assert all(item["cognition_revision"] == 1 for item in confirmed_candidates)
