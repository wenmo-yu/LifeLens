"""Fixed synthetic fixtures and capability gating for chat-insight analysis."""

import json
from pathlib import Path

FIXTURES = Path(__file__).with_name("chat_insight_fixtures_v1.jsonl")
REPORT = Path(__file__).parents[2] / "docs" / "evidence" / "s8-model-quality.json"
VERSION = "chat-insight-fixtures-v1"


def load_fixtures() -> list[dict]:
    rows = [
        json.loads(line)
        for line in FIXTURES.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return rows


def validate_fixtures(rows: list[dict]) -> None:
    assert len(rows) >= 200, "评测集至少需要 200 个独立片段"
    assert len({row["id"] for row in rows}) == len(rows), "样本 ID 必须唯一"
    assert sum(row["split"] == "holdout" for row in rows) >= 40, "留出集不足"
    assert any(row["injection"] for row in rows), "缺少提示注入反例"
    assert any(not row["allowed_inference"] for row in rows), "缺少禁止推断样本"
    assert any(row["sensitive"] for row in rows), "缺少敏感信息样本"
    for row in rows:
        assert row["quote_end"] > row["quote_start"] >= 0
        assert row["source_role"] in ("self", "other")


def load_report() -> dict | None:
    if not REPORT.exists():
        return None
    try:
        report = json.loads(REPORT.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    if report.get("fixtures_version") != VERSION:
        return None
    return report


def capability(model_available: bool) -> dict:
    """Return the highest capability level supported by actual evidence.

    Mock tests and a merely reachable model never unlock L2/L3. A fixed,
    externally reviewed quality report is required for those levels.
    """
    report = load_report()
    l2 = bool(report and report.get("l2_passed"))
    l3 = bool(report and report.get("l3_passed"))
    levels = [
        {"level": "L0", "name": "仅归档与人工核对", "available": True},
        {"level": "L1", "name": "基础结构输出", "available": model_available},
        {"level": "L2", "name": "证据提取", "available": l2},
        {"level": "L3", "name": "多证据综合", "available": l3},
    ]
    enabled = [item["level"] for item in levels if item["available"]]
    return {
        "fixtures_version": VERSION,
        "fixture_count": len(load_fixtures()),
        "levels": levels,
        "enabled": enabled[-1] if enabled else "L0",
        "report_present": report is not None,
        "blocked_reason": None if report else "缺少真实模型质量报告",
    }
