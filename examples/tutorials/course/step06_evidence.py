"""贯穿练习 06：写入第一条证据，产出写入 state/evidence.json。

对应课程：tutorials/06-写入第一条证据.md
运行：python3 examples/tutorials/course/step06_evidence.py [服务地址]
前置：本机 Demo 服务已启动（第 09 课）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_TUTORIALS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_TUTORIALS))
from _client import check, request, tutorial_user  # noqa: E402
import course.state as state  # noqa: E402

USER = tutorial_user("course-06")
CONTENT = "我用 Python 做过一个课程项目，只在本机演示。"


def main() -> None:
    # 接上第 05 课的模型理解（可选读取，缺失不阻断本课程）
    if state.exists("model_map"):
        m = state.read("model_map")
        check(m["dedup_key"] == ["user_id", "content_hash"], "去重键认知有误")

    status, payload = request(
        "POST",
        "/api/v1/evidence/text",
        body={
            "user_id": USER,
            "source_type": "self_statement",
            "source_name": "course-self-note",
            "content": CONTENT,
        },
    )
    check(status == 201, f"期望 201，实际 {status}")
    items = payload.get("items") or []
    check(bool(items), "返回里没有 items")
    first = items[0]
    evidence_id = first.get("id")
    check(bool(evidence_id), "Evidence ID 是空的")
    check(first.get("content", "").startswith("我用 Python"), "返回内容不对")

    state.write(
        "evidence",
        {
            "user_id": USER,
            "evidence_id": evidence_id,
            "content": first["content"],
            "source_type": first.get("source_type"),
            "count": payload.get("count"),
        },
    )
    print(f"HTTP {status}，count={payload.get('count')}")
    print(f"证据 ID：{evidence_id}")
    print("OK：写入 state/evidence.json，下一课读它。")


if __name__ == "__main__":
    main()
