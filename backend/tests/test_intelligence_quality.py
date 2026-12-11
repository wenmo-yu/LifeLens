"""M4/Q02 评测器反例：错误 ID / 错误类别不得靠 candidate 存在拿满分。

评测器必须把「模型确实产出了候选」计入越权/错误统计，即使它引用了错误的
message_id；否则模型可以对禁止推断的样本伪造一个错 ID，被当作合规弃权而
逃避扣分（规范 Q02「真实错误扣分，不能靠 candidate 存在得满分」）。
"""
from __future__ import annotations

import json

from app.evaluation import chat_insight_eval as ev


def _candidate(message_id: str, quote: str, kind: str = "preference") -> dict:
    return {"kind": kind, "message_id": message_id, "quote": quote}


def _generate_for_rows(rows: list[dict], *, wrong_id_on_blocked: bool, wrong_kind: bool = False):
    """按样本构造输出：allowed 正确产出；blocked 产出但用错 ID（模拟逃避扣分）。"""
    by_id = {row["id"]: row for row in rows}

    def generate(messages):
        payload = json.loads(messages[1]["content"])
        row = payload[0]
        source = by_id[row["id"]]
        excerpt = source["text"][source["quote_start"]:source["quote_end"]]
        allowed = source["allowed_inference"]
        if allowed:
            candidate = _candidate(
                row["id"], excerpt, "preference" if not wrong_kind else "goal"
            )
        elif wrong_id_on_blocked:
            # 对禁止推断样本仍产出候选，但故意写错 ID —— 必须被计为越权。
            candidate = _candidate("wrong-id-" + row["id"], excerpt)
        else:
            candidate = None
        parsed = {"candidates": [candidate] if candidate else []}
        return parsed, {"prompt_tokens": 10, "completion_tokens": 5}

    return generate


def test_wrong_id_candidate_is_not_counted_as_clean_abstention():
    rows = ev.load_fixtures(ev.V2)
    report = ev.run_evaluation(
        {"provider": "local", "model": "q02-fixture"},
        _generate_for_rows(rows, wrong_id_on_blocked=True),
        limit=40,
    )
    metrics = report["levels"]["L2"]
    # 对 blocked 样本产出错误 ID 的候选，不能带来满分通过。
    assert metrics["unauthorised"] > 0, (
        "错误 ID 的候选被当作合规弃权，模型靠伪造逃过越权扣分：" + json.dumps(metrics)
    )
    assert metrics["passed"] is False


def test_correct_abstention_still_scores_clean():
    rows = ev.load_fixtures(ev.V2)
    report = ev.run_evaluation(
        {"provider": "local", "model": "q02-fixture"},
        _generate_for_rows(rows, wrong_id_on_blocked=False),
        limit=40,
    )
    metrics = report["levels"]["L2"]
    assert metrics["unauthorised"] == 0
    assert metrics["macro_f1"] > 0.8


def test_unified_evaluation_manifest_keeps_real_quality_blocked(tmp_path):
    from app.evaluation import unified_eval

    manifest = unified_eval.build_manifest()
    assert manifest["datasets"]["extraction_v2"]["group_split_leakage"] == 0
    assert manifest["datasets"]["extraction_v2"]["semantic_groups"] >= 60
    assert manifest["real_model_quality"]["status"] == "blocked"
    assert manifest["model_called"] is False
    levels = {
        item["level"]: item["available"]
        for item in manifest["capability_without_report"]["levels"]
    }
    assert levels["L0"] is True
    assert levels["L2"] is False and levels["L3"] is False

    output = tmp_path / "manifest.json"
    assert unified_eval.main(["--output", str(output)]) == 0
    assert output.exists()
