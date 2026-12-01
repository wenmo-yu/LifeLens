"""贯穿练习 07：验证证据去重，产出写入 state/evidence_dedup.json。

对应课程：tutorials/07-去重与来源合并.md
运行：python3 examples/tutorials/course/step07_dedup.py [服务地址]
前置：第 06 课的 state/evidence.json + 本机 Demo 服务。
"""
from __future__ import annotations

import sys
from pathlib import Path

_TUTORIALS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_TUTORIALS))
from _client import check, request, tutorial_user  # noqa: E402
import course.state as state  # noqa: E402

USER_A = tutorial_user("course-07-a")
USER_B = tutorial_user("course-07-b")
CONTENT = "我用 Python 做过一个课程项目，只在本机演示。"


def ingest(user: str) -> str:
    status, payload = request(
        "POST",
        "/api/v1/evidence/text",
        body={
            "user_id": user,
            "source_type": "self_statement",
            "source_name": "course-dedup-note",
            "content": CONTENT,
        },
    )
    check(status == 201, f"期望 201，实际 {status}")
    items = payload.get("items") or []
    check(bool(items) and bool(items[0].get("id")), "没拿到 Evidence ID")
    return items[0]["id"]


def main() -> None:
    prior = state.read("evidence")
    print(f"接上第 06 课：{prior['evidence_id']}")

    id_a1 = ingest(USER_A)
    id_a2 = ingest(USER_A)
    id_b = ingest(USER_B)

    check(id_a1 == id_a2, "同用户同内容应复用同一 ID")
    check(id_a1 != id_b, "不同用户不应复用同一 ID")

    state.write(
        "evidence_dedup",
        {
            "user_a_first": id_a1,
            "user_a_second": id_a2,
            "user_b": id_b,
            "dedup_key": ["user_id", "content_hash"],
            "verified": True,
        },
    )
    print(f"用户 A 两次：{id_a1} / {id_a2}（应相同）")
    print(f"用户 B 同内容：{id_b}（应不同）")
    print("OK：写入 state/evidence_dedup.json。")


if __name__ == "__main__":
    main()
