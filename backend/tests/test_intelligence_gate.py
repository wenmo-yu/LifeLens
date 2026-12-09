"""M1 反例：统一 Gate 的 deny 响应不得携带正文/引句（K08）。"""
from __future__ import annotations

import pytest

from app.evaluation import chat_insight_eval  # noqa: F401 - 确保评测模块可导入
from app.services import personal_evidence_policy as policy

pytestmark = pytest.mark.asyncio


def _denied_result_has_no_body(result: dict) -> bool:
    """A denied result must strip every body-bearing field."""
    if result.get("allowed"):
        return True
    for key in ("excerpt", "excerpts"):
        if result.get(key):
            return False
    return True


async def test_denied_result_strips_excerpt_and_excerpts():
    """构造一个含正文的来源，验证 denied 响应不泄漏正文。"""
    source = {
        "status": "active",
        "excerpt": "这是本人的隐私正文",
        "excerpts": [{"quote": "隐私引句", "message_id": "m1", "start": 0, "end": 4}],
        "subject": "self",
        "evidence_allowed": False,
        "allowed_purposes": [],
    }
    result = policy._result(source, "assistant", False, "status_not_confirmed", source["excerpt"])
    assert _denied_result_has_no_body(result), (
        f"deny 响应泄漏正文: excerpt={result.get('excerpt')} excerpts={result.get('excerpts')}"
    )


async def test_disabled_result_has_no_body():
    result = policy.disabled_result("model_unavailable")
    assert _denied_result_has_no_body(result)
