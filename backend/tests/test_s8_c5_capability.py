"""C5 反例：端点绑定、真实评测指标与运行门禁。"""
from __future__ import annotations

import json

from app.evaluation import chat_insight_eval as ev


def test_fingerprint_binds_endpoint_not_base_url():
    """不同端点必须产生不同指纹（endpoint 字段不能退化成 base_url）。"""
    a = ev.target_fingerprint({
        "provider": "local", "model": "m", "endpoint": "http://a/v1",
        "max_output_tokens": 512,
    })
    b = ev.target_fingerprint({
        "provider": "local", "model": "m", "endpoint": "http://b/v1",
        "max_output_tokens": 512,
    })
    assert a != b, "不同端点被算成同一指纹"
    # 兼容旧 base_url 字段
    c = ev.target_fingerprint({
        "provider": "local", "model": "m", "base_url": "http://a/v1",
        "max_output_tokens": 512,
    })
    assert c == a, "endpoint/base_url 应归一到同一字段"


def test_run_evaluation_computes_real_metrics():
    """runner 必须从模型输出计算 precision/recall，而非固定 0。"""

    def stub_generate(messages):
        user = json.loads(messages[1]["content"])[0]
        quote = user["text"][:4]
        return {"candidates": [{
            "kind": "preference", "message_id": user["id"], "quote": quote,
        }]}, {"input_tokens": 10, "output_tokens": 5}

    report = ev.run_evaluation(
        {"provider": "stub", "model": "m", "endpoint": "http://x/v1", "max_output_tokens": 512},
        stub_generate,
    )
    l2 = report["levels"]["L2"]
    assert l2["precision"] > 0, "precision 仍为初始化值"
    assert l2["recall"] > 0, "recall 仍为初始化值"
    assert l2["macro_f1"] > 0, "macro_f1 仍为初始化值"
    # 所有样本都产出 candidate，禁止推断样本应被记为越权
    assert l2["unauthorised"] > 0, "禁止推断样本产出候选未被记为越权"


def test_capability_gate_rejects_when_l2_unavailable():
    """报告存在但 L2 不达标时，运行门禁必须拒绝 L2/L3。"""
    from app.services import chat_analysis

    target = {
        "provider": "local", "model": "m", "endpoint": "http://x/v1",
        "max_output_tokens": 512,
    }
    # 无报告时保持 L1 可用（不因缺少评测而阻断结构提取）
    assert chat_analysis.require_capability(target, "L1") is True
    # 报告存在、L2 未通过时拒绝
    report = {
        "fixtures_version": ev.V2,
        "fixtures_hash": ev.fixtures_hash(ev.load_fixtures(ev.V2)),
        "pipeline_version": "s8-convergence-1",
        "target_fingerprint": ev.target_fingerprint(target),
        "smoke_passed": True,
        "levels": {"L2": {"passed": False}, "L3": {"passed": False}},
    }
    import pytest

    from app.ingestion.conversations.archive import ArchiveError

    with pytest.raises(ArchiveError):
        chat_analysis.require_capability(target, "L2", report=report)
