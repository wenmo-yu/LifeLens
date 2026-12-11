"""M4: one manifest for the frozen evaluation datasets and capability gates.

This tool does not run a model and does not issue a quality verdict. It proves
that datasets are present, group-separated and hashed, and records that real
L2/L3 quality remains blocked without an authorized, reviewed report.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from app.evaluation import chat_insight_eval as ev


def build_manifest() -> dict:
    v2 = ev.load_fixtures(ev.V2)
    ev.validate_fixtures(v2, ev.V2)
    synthesis = ev.load_synthesis_fixtures()
    groups: dict[str, set[str]] = {}
    for row in v2:
        groups.setdefault(row["template_key"], set()).add(row["split"])
    assert all(len(splits) == 1 for splits in groups.values()), "语义模板族跨 split 泄漏"
    assert all("api_key" not in json.dumps(row).lower() for row in v2 + synthesis)
    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "datasets": {
            "extraction_v2": {
                "version": ev.V2,
                "sample_count": len(v2),
                "hash": ev.fixtures_hash(v2),
                "splits": sorted({row["split"] for row in v2}),
                "semantic_groups": len(groups),
                "group_split_leakage": 0,
            },
            "synthesis_v1": {
                "version": ev.SYNTHESIS_VERSION,
                "sample_count": len(synthesis),
                "hash": ev.fixtures_hash(synthesis),
                "splits": sorted({row["split"] for row in synthesis}),
            },
        },
        "thresholds": ev.THRESHOLDS,
        "capability_without_report": ev.capability(False),
        "real_model_quality": {
            "status": "blocked",
            "reason": "无经复核的代表性模型报告与真实授权样本；合成 runner 不解锁 L2/L3。",
        },
        "negative_tests": [
            "test_intelligence_quality.py::test_wrong_id_candidate_is_not_counted_as_clean_abstention",
            "test_intelligence_quality.py::test_correct_abstention_still_scores_clean",
        ],
        "model_called": False,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    manifest = build_manifest()
    rendered = json.dumps(manifest, ensure_ascii=False, indent=2)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
