"""J1–J6 端到端旅程骨架（M0）。

J1 的「真实资料→可核对消息」片段已落地；后续片段随 M1–M4 填实，
未实现的旅程用 skip 明确登记，绝不以空断言冒充通过。
"""
from __future__ import annotations

import json
from datetime import UTC

import pytest

from app.schemas.personal_import import ImportDraft
from app.services import personal_import as imp

pytestmark = pytest.mark.asyncio


def _draft() -> ImportDraft:
    rows = [
        {"type": "user", "sessionId": "s1", "timestamp": "2026-09-08T09:00:00Z",
         "message": {"role": "user", "content": "我更喜欢上午学习。"}},
        {"type": "assistant", "sessionId": "s1", "timestamp": "2026-09-08T09:01:00Z",
         "message": {"role": "assistant", "content": "记下了。"}},
        {"type": "user", "sessionId": "s1", "timestamp": "2026-10-12T20:00:00Z",
         "message": {"role": "user", "content": "工作日早晨忙，晚上才能集中。"}},
    ]
    return ImportDraft(
        filename="chat.jsonl",
        content="\n".join(json.dumps(r, ensure_ascii=False) for r in rows),
    )


async def test_j1_real_material_to_reviewable_messages():
    """J1 片段：用户提供 AI 对话 → 解析出带时间/角色的可核对消息。"""
    preview = imp.preview(_draft())
    assert preview.format == "claude"
    assert preview.message_count == 3
    assert preview.conversation_count == 1
    # 只保留本人与助手对话，角色可区分，时间可追溯
    roles = {message.role for message in preview.messages}
    assert roles == {"user", "assistant"}
    assert any("上午学习" in message.excerpt for message in preview.messages)
    assert any(message.occurred_at is not None for message in preview.messages)


@pytest.mark.skip(reason="M1：Finding 权威与确认事务尚未落地")
async def test_j1_to_confirmed_claim():
    pass


async def test_j2_cross_source_cognition_and_change(session_factory):
    """J2：多时段、多来源自述在主题时间线中呈现变化、支持、范围与未知项。"""
    from datetime import date, datetime, timedelta
    from uuid import uuid4

    from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
    from app.services import intelligence_topics as topics

    now = datetime.now(UTC)
    async with session_factory() as db:
        owner = "j2-journey"
        old_claim = PersonalClaim(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
            subject_key="learning_time", kind="preference", privacy_scope="personal",
            allowed_purposes=["self"], revision=1, created_at=now,
        )
        new_claim = PersonalClaim(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
            subject_key="learning_time", kind="preference", privacy_scope="personal",
            allowed_purposes=["self"], revision=1, created_at=now,
        )
        db.add(old_claim)
        db.add(new_claim)
        db.add(PersonalClaimVersion(
            claim_id=old_claim.id, revision=1, user_id=owner,
            subject_key="learning_time", value={"text": "我更喜欢上午学习。"},
            valid_from=date(2026, 9, 8), valid_to=None, date_precision="day",
            known_from=now - timedelta(days=60), known_to=None,
            recorded_at=now, approval_status="confirmed",
            source_refs=["chat-insight:sep-chat"], supersedes_id=None,
            context_excerpt="我更喜欢上午学习。",
        ))
        db.add(PersonalClaimVersion(
            claim_id=new_claim.id, revision=1, user_id=owner,
            subject_key="learning_time", value={"text": "工作日早晨忙，晚上学习更合适。"},
            valid_from=date(2026, 10, 12), valid_to=None, date_precision="day",
            known_from=now - timedelta(days=10), known_to=None,
            recorded_at=now, approval_status="confirmed",
            source_refs=["record:oct-note"], supersedes_id=old_claim.id,
            context_excerpt="工作日早晨忙，晚上学习更合适。",
        ))
        await db.flush()

        page = await topics.topic_timeline(db, owner, limit=20)
        topic = next(item for item in page["topics"] if item["topic_key"] == "learning_time")
        entries = topic["entries"]
        assert len(entries) == 2
        assert [item["statement"] for item in entries] == [
            "我更喜欢上午学习。", "工作日早晨忙，晚上学习更合适。",
        ]
        # 变化被显式呈现：新版本反例指向旧陈述，支持来源保持精确且不混淆
        assert entries[1]["counter"][0]["statement"] == "我更喜欢上午学习。"
        assert entries[0]["support"] == ["chat-insight:sep-chat"]
        assert entries[1]["support"] == ["record:oct-note"]
        # 明确未知项与本地聚合标识，不宣称语义综合或跨场景稳定规律
        assert page["is_semantic_synthesis"] is False
        assert "current_applicability_unknown" in entries[1]["unknowns"]


async def test_j3_evidence_driven_interview(session_factory):
    """J3：未解决认知生成带证据的追问；回答经确认形成新自述，不改写旧结论。"""
    from datetime import datetime
    from uuid import uuid4

    from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
    from app.services import intelligence_interview as interview
    from app.services import personal_profile as profile

    now = datetime.now(UTC)
    async with session_factory() as db:
        owner = "j3-journey"
        claim = PersonalClaim(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
            subject_key="custom.j3_topic", kind="preference", privacy_scope="personal",
            allowed_purposes=["self"], revision=1, created_at=now,
        )
        db.add(claim)
        db.add(PersonalClaimVersion(
            claim_id=claim.id, revision=1, user_id=owner, subject_key=claim.subject_key,
            value={"text": "我大概喜欢阅读。"}, valid_from=None, valid_to=None,
            date_precision="unknown", known_from=now, known_to=None, recorded_at=now,
            approval_status="confirmed", source_refs=[], supersedes_id=None,
            context_excerpt="我大概喜欢阅读。",
        ))
        await db.flush()

        page = await interview.question_candidates(db, owner, limit=20)
        candidate = next(
            item for item in page["candidates"] if item["topic_key"] == "custom.j3_topic"
        )
        assert candidate["trigger"] in {"no_precise_source", "time_unknown"}
        assert candidate["question_version"] == 1
        assert candidate["prompt"]

        # 用户回答形成新的自述候选，确认后是独立的新版本；旧陈述不被就地改写。
        new_claim = await profile.create_claim(
            db, owner,
            {
                "subject_key": "custom.j3_topic", "kind": "self_report",
                "value": {"text": "我通常在周末上午阅读一小时。"},
                "source_refs": ["manual:profile"], "date_precision": "day",
            },
            request_key=str(uuid4()),
        )
        confirmed = await profile.decide_claim(
            db, owner, new_claim.id, new_claim.revision, "confirm"
        )
        assert confirmed.approval_status == "confirmed"
        old = await db.get(PersonalClaimVersion, (claim.id, 1))
        assert old.value["text"] == "我大概喜欢阅读。"


async def test_j4_personalised_assistant(session_factory):
    """J4：助手在选中陈述范围内去重重复表达、单独呈现反例，且用途经 Gate 校验。"""
    from datetime import datetime
    from uuid import uuid4

    from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
    from app.services import intelligence_assistant as assistant

    now = datetime.now(UTC)
    async with session_factory() as db:
        owner = "j4-journey"
        old = PersonalClaim(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
            subject_key="custom.j4_topic", kind="preference", privacy_scope="personal",
            allowed_purposes=["self"], revision=1, created_at=now,
        )
        new = PersonalClaim(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
            subject_key="custom.j4_topic", kind="preference", privacy_scope="personal",
            allowed_purposes=["self"], revision=1, created_at=now,
        )
        db.add(old)
        db.add(new)
        for claim, text, supersedes in (
            (old, "我更喜欢上午学习。", None),
            (new, "晚上学习更合适。", old.id),
        ):
            db.add(PersonalClaimVersion(
                claim_id=claim.id, revision=1, user_id=owner, subject_key=claim.subject_key,
                value={"text": text}, valid_from=None, valid_to=None, date_precision="day",
                known_from=now, known_to=None, recorded_at=now,
                approval_status="confirmed", source_refs=[f"record:{claim.id}:1"],
                supersedes_id=supersedes, context_excerpt=text,
            ))
        await db.flush()

        brief = await assistant.balanced_context(
            db, owner, claim_ids=[old.id, new.id], purpose="self"
        )
        topic = next(item for item in brief["topics"] if item["topic_key"] == "custom.j4_topic")
        supports = [item["statement"] for item in topic["support_statements"]]
        counters = [item["statement"] for item in topic["counter_statements"]]
        assert "晚上学习更合适。" in supports
        assert "我更喜欢上午学习。" in counters
        assert brief["is_semantic_synthesis"] is False
        # 超出授权的用途不得读取（self only 的陈述不能用于 export）
        exported = await assistant.balanced_context(
            db, owner, claim_ids=[old.id, new.id], purpose="export"
        )
        assert all(not item["topics"] for item in [exported])


@pytest.mark.skip(
    reason="M3：project→目标→账本业务链路已在 test_s8_convergence.py / "
    "test_personal_planning* 覆盖；跨页面单一旅程 harness 待串联，不以空断言冒充通过。",
)
async def test_j5_cognition_to_action():
    pass


@pytest.mark.skip(
    reason="M3/M4：增量覆盖/依赖失效/身份纠错已在 test_s8_convergence.py、"
    "test_chat_lifecycle_s8.py、test_s8_c4_version_consistency.py 覆盖；"
    "跨页面单一旅程 harness 待串联，不以空断言冒充通过。",
)
async def test_j6_continuous_update_and_correction():
    pass
