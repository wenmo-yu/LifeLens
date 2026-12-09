"""J2 跨来源主题时间线反例（先失败后实现）。

时间线把已确认的权威陈述按主题聚合、按时间排序，展示支持、反例、
适用范围与未知项；明确标注为本地确定性聚合，不冒充 L3 语义综合。
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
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
    claim: PersonalClaim, text: str, *, revision: int = 1, valid_from: date | None = None,
    known_from: datetime | None = None, status: str = "confirmed",
    source_refs: list[str] | None = None, supersedes_id: str | None = None,
) -> PersonalClaimVersion:
    stamp = known_from or _stamp()
    return PersonalClaimVersion(
        claim_id=claim.id, revision=revision, user_id=claim.user_id,
        subject_key=claim.subject_key, value={"text": text},
        valid_from=valid_from, valid_to=None,
        date_precision="day" if valid_from else "unknown",
        known_from=stamp, known_to=None, recorded_at=stamp,
        approval_status=status,
        source_refs=source_refs if source_refs is not None else [f"record:{uuid4()}"],
        supersedes_id=supersedes_id, context_excerpt=text,
    )


async def test_topic_timeline_orders_versions_and_separates_support_counter(session_factory):
    """同一主题按时间排序，旧陈述作为反例/变化，精确来源与范围保留。"""
    from app.services import intelligence_topics as topics

    async with session_factory() as db:
        owner = "s8-j2-timeline"
        early = _stamp() - timedelta(days=60)
        later = _stamp() - timedelta(days=10)
        old = _claim(owner, "learning_time")
        new = _claim(owner, "learning_time")
        new.revision = 1
        db.add(old)
        db.add(new)
        db.add(_version(
            old, "我更喜欢上午学习。", valid_from=date(2026, 9, 1), known_from=early,
            source_refs=["chat-insight:old-1"],
        ))
        db.add(_version(
            new, "工作日早晨忙，现在晚上学习更合适。", valid_from=date(2026, 10, 12),
            known_from=later, source_refs=["record:new-1"], supersedes_id=old.id,
        ))
        # 一个独立主题，不应混进学习时间线
        other = _claim(owner, "reading_interest")
        db.add(other)
        db.add(_version(
            other, "我对天文摄影感兴趣。", valid_from=date(2026, 9, 20), known_from=early
        ))
        await db.flush()

        page = await topics.topic_timeline(db, owner, limit=20)

        assert page["level"] == "local_aggregation"
        assert page["pipeline"] == "topic-timeline-1"
        assert page["is_semantic_synthesis"] is False
        by_key = {topic["topic_key"]: topic for topic in page["topics"]}
        assert "learning_time" in by_key
        assert "reading_interest" in by_key
        entries = by_key["learning_time"]["entries"]
        # 按观察时间从早到晚
        assert len(entries) == 2
        assert entries[0]["statement"] == "我更喜欢上午学习。"
        assert entries[1]["statement"] == "工作日早晨忙，现在晚上学习更合适。"
        # 新版本标记变化与反例（取代旧陈述）
        assert entries[1]["supersedes"] is not None
        assert entries[0]["support"] == ["chat-insight:old-1"]
        assert entries[1]["support"] == ["record:new-1"]
        # 范围来自权威有效期与日期精度
        assert entries[1]["scope"]["valid_from"] == "2026-10-12"
        assert entries[1]["scope"]["date_precision"] == "day"
        # 未知项明确列出，不伪造当前适用性
        assert "current_applicability_unknown" in entries[1]["unknowns"]


async def test_topic_timeline_excludes_non_confirmed_and_cross_owner(session_factory):
    """只聚合本人已确认且未撤回的权威陈述；待审/跨账号不混入。"""
    from app.services import intelligence_topics as topics

    async with session_factory() as db:
        owner = "s8-j2-owner"
        other = "s8-j2-other"
        confirmed = _claim(owner, "topic_ok")
        db.add(confirmed)
        db.add(_version(confirmed, "已确认的自述。"))
        pending = _claim(owner, "topic_pending")
        db.add(pending)
        db.add(_version(pending, "待审核自述。", status="needs_review"))
        withdrawn = _claim(owner, "topic_withdrawn")
        db.add(withdrawn)
        db.add(_version(withdrawn, "已撤回自述。", status="withdrawn"))
        foreign = _claim(other, "topic_foreign")
        db.add(foreign)
        db.add(_version(foreign, "其他账号自述。"))
        await db.flush()

        page = await topics.topic_timeline(db, owner, limit=20)
        keys = {topic["topic_key"] for topic in page["topics"]}
        assert "topic_ok" in keys
        assert "topic_pending" not in keys
        assert "topic_withdrawn" not in keys
        assert "topic_foreign" not in keys


async def test_topic_timeline_paginates_by_topic(session_factory):
    """按主题分页，游标稳定；未知项对无来源/无日期的场景如实标注。"""
    from app.services import intelligence_topics as topics

    async with session_factory() as db:
        owner = "s8-j2-page"
        for i in range(3):
            claim = _claim(owner, f"topic_{i}")
            db.add(claim)
            db.add(_version(
                claim, f"自述内容 {i}。", source_refs=[] if i == 0 else None,
            ))
        await db.flush()

        first = await topics.topic_timeline(db, owner, limit=2)
        assert len(first["topics"]) == 2
        assert first["next_offset"] == 2
        second = await topics.topic_timeline(db, owner, limit=2, offset=2)
        assert len(second["topics"]) == 1
        assert second["next_offset"] is None
        no_source = [t for t in first["topics"] if t["topic_key"] == "topic_0"][0]["entries"][0]
        assert "no_precise_source" in no_source["unknowns"]
        assert "time_unknown" in no_source["unknowns"]
