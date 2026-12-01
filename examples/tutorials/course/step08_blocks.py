"""贯穿练习 08：上传 DOCX，观察解析后的证据块，产出写入 state/blocks.json。

对应课程：tutorials/08-文档解析DOCX变成带位置的块.md
运行：python3 examples/tutorials/course/step08_blocks.py [服务地址]
前置：第 07 课的 state/evidence_dedup.json + 本机服务。
说明：用 Python 标准库手工构造 multipart/form-data，不依赖 requests。
"""
from __future__ import annotations

import json
import sys
import urllib.request
import uuid
from pathlib import Path

_TUTORIALS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TUTORIALS))
import course.state as state  # noqa: E402
from _client import base_url, check, tutorial_user  # noqa: E402

USER = tutorial_user("course-08")
DOCX = _TUTORIALS / "fixtures" / "demo-a.docx"


def upload_docx(user: str, path: Path) -> tuple[int, dict]:
    boundary = f"----course{uuid.uuid4().hex}"
    body = bytearray()
    for name, value in (("user_id", user), ("source_type", "resume")):
        body += (
            f"--{boundary}\r\n"
            f"Content-Disposition: form-data; name=\"{name}\"\r\n\r\n"
            f"{value}\r\n"
        ).encode()
    body += (
        f"--{boundary}\r\n"
        f"Content-Disposition: form-data; name=\"upload\"; filename=\"{path.name}\"\r\n"
        "Content-Type: application/vnd.openxmlformats-officedocument."
        "wordprocessingml.document\r\n\r\n"
    ).encode()
    body += path.read_bytes()
    body += f"\r\n--{boundary}--\r\n".encode()

    req = urllib.request.Request(
        base_url() + "/api/v1/evidence/file",
        data=bytes(body),
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"上传返回 HTTP {exc.code}: {detail}") from exc


def main() -> None:
    prior = state.read("evidence_dedup")
    check(prior.get("verified") is True, "请先跑第 07 课的去重实验")
    check(DOCX.exists(), f"夹具文件不存在：{DOCX}")

    status, payload = upload_docx(USER, DOCX)
    check(status == 201, f"期望 201，实际 {status}")
    items = payload.get("items") or []
    check(bool(items), "解析后没有证据块")

    blocks = []
    for item in items:
        blocks.append({
            "evidence_id": item.get("id"),
            "chunk_index": item.get("chunk_index"),
            "source_name": item.get("source_name"),
            "content_preview": (item.get("content") or "")[:60],
        })

    state.write("blocks", {
        "source_file": DOCX.name,
        "user_id": USER,
        "count": payload.get("count", len(blocks)),
        "blocks": blocks,
    })
    print(f"HTTP {status}，解析出 {len(blocks)} 个证据块")
    for b in blocks[:3]:
        print(f"  块 {b['chunk_index']}: {b['content_preview']}")
    print("OK：写入 state/blocks.json。")


if __name__ == "__main__":
    main()
