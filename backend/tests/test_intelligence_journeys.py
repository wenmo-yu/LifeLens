"""J1–J6 端到端旅程骨架（M0）。

J1 的「真实资料→可核对消息」片段已落地；后续片段随 M1–M4 填实，
未实现的旅程用 skip 明确登记，绝不以空断言冒充通过。
"""
from __future__ import annotations

import json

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


@pytest.mark.skip(reason="M2：跨来源主题/综合/访谈尚未落地")
async def test_j2_cross_source_cognition_and_change():
    pass


@pytest.mark.skip(reason="M2：证据驱动访谈尚未接入统一 Finding")
async def test_j3_evidence_driven_interview():
    pass


@pytest.mark.skip(reason="M3：助手上下文推荐与授权尚未接入统一 Gate")
async def test_j4_personalised_assistant():
    pass


@pytest.mark.skip(reason="M3：认知→目标→账本尚未全消费者接入")
async def test_j5_cognition_to_action():
    pass


@pytest.mark.skip(reason="M3/M4：增量与依赖失效闭环尚未全量验收")
async def test_j6_continuous_update_and_correction():
    pass
