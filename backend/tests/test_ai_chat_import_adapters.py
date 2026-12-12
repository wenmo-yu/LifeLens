"""M1-a 反例：AI 聊天历史导入兼容 Codex / Claude Code / WorkBuddy。

样本为合成数据，结构对齐本机观察到的真实格式；不含任何真实私人正文。
"""
from __future__ import annotations

import json

import pytest

from app.schemas.personal_import import ImportDraft
from app.services import personal_import as imp

pytestmark = pytest.mark.asyncio


def _draft(filename: str, obj: object) -> ImportDraft:
    return ImportDraft(filename=filename, content=json.dumps(obj, ensure_ascii=False))


def _codex_sample() -> dict:
    # Codex rollout: 顶层每行 {timestamp,type,payload}；response_item 含 role/content
    return {
        "jsonl": [
            {"timestamp": "2026-11-18T09:00:00Z", "type": "session_meta",
             "payload": {"id": "sess-codex-1", "session_id": "sess-codex-1"}},
            {"timestamp": "2026-11-18T09:01:00Z", "type": "response_item",
             "payload": {"type": "message", "id": "m1", "role": "user",
                         "content": [{"type": "input_text", "text": "我更喜欢上午学习。"}]}},
            {"timestamp": "2026-11-18T09:02:00Z", "type": "response_item",
             "payload": {"type": "message", "id": "m2", "role": "assistant",
                         "content": [{"type": "output_text", "text": "收到。"}]}},
            {"timestamp": "2026-11-18T09:03:00Z", "type": "response_item",
             "payload": {"type": "message", "id": "m3", "role": "developer",
                         "content": [{"type": "input_text", "text": "系统指令"}]}},
        ]
    }


def _claude_sample() -> dict:
    return {
        "jsonl": [
            {"type": "user", "sessionId": "sess-claude-1", "timestamp": "2026-12-01T10:00:00Z",
             "message": {"role": "user", "content": "我在准备面试。"}},
            {"type": "assistant", "sessionId": "sess-claude-1", "timestamp": "2026-12-01T10:01:00Z",
             "message": {"role": "assistant", "content": [
                 {"type": "text", "text": "好的。"}]}},
        ]
    }


def _workbuddy_sample() -> dict:
    return {
        "jsonl": [
            {"type": "session-meta", "id": "s1", "sessionId": "sess-wb-1",
             "timestamp": "2026-12-02T09:00:00Z", "meta": {}},
            {"type": "message", "id": "m1", "sessionId": "sess-wb-1",
             "timestamp": "2026-12-02T09:05:00Z", "role": "user",
             "content": [{"type": "input_text", "text": "我对天文摄影很感兴趣。"}]},
            {"type": "message", "id": "m2", "sessionId": "sess-wb-1",
             "timestamp": "2026-12-02T09:06:00Z", "role": "assistant",
             "content": [{"type": "input_text", "text": "了解。"}]},
        ]
    }


def _raw(sample: dict) -> ImportDraft:
    """Adapters consume raw JSONL text; wrap the sample's jsonl list into lines."""
    text = "\n".join(json.dumps(row, ensure_ascii=False) for row in sample["jsonl"])
    return ImportDraft(filename="chat.jsonl", content=text)


async def test_codex_rollout_is_recognised():
    parsed = imp.parse_source(_raw(_codex_sample()))
    assert parsed.source_format == "codex", parsed.source_format
    roles = {m.role for m in parsed.messages}
    assert "user" in roles and "assistant" in roles
    # developer 系统指令不得成为对话消息
    assert "developer" not in roles
    assert any("上午学习" in m.content for m in parsed.messages)
    assert parsed.messages[0].occurred_at is not None


async def test_claude_code_is_recognised():
    parsed = imp.parse_source(_raw(_claude_sample()))
    assert parsed.source_format == "claude", parsed.source_format
    assert any(m.role == "user" and "面试" in m.content for m in parsed.messages)
    assert any(m.role == "assistant" for m in parsed.messages)


async def test_workbuddy_is_recognised():
    parsed = imp.parse_source(_raw(_workbuddy_sample()))
    assert parsed.source_format == "workbuddy", parsed.source_format
    assert any(m.role == "user" and "天文摄影" in m.content for m in parsed.messages)


async def test_credentials_are_redacted_in_all_formats():
    sample = _codex_sample()
    sample["jsonl"][1]["payload"]["content"][0]["text"] = "key sk-abcdefghijklmnop1234 请保存"
    parsed = imp.parse_source(_raw(sample))
    assert all("sk-abcdefghijklmnop1234" not in m.content for m in parsed.messages)


async def test_preview_exposes_new_formats():
    from app.schemas.personal_import import ImportPreview

    for sample, expected in (
        (_codex_sample(), "codex"),
        (_claude_sample(), "claude"),
        (_workbuddy_sample(), "workbuddy"),
    ):
        preview = imp.preview(_raw(sample))
        assert isinstance(preview, ImportPreview)
        assert preview.format == expected
