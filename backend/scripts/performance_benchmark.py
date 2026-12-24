"""Repeatable local resource benchmark for the LifeLens product kernel (M4/Q08).

The parser stage exercises a 100k-message synthetic import; the pagination stage
exercises real service pagination over a smaller SQLite corpus. Nothing is sent
to a remote service and no model is called.
"""

from __future__ import annotations

import argparse
import io
import json
import platform
import tempfile
import time
import tracemalloc
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import Base
from app.ingestion.conversations.archive import parse
from app.models.chat_archive import ChatArchiveMessage, ChatArchiveSession
from app.schemas.chat_archive import ChatWindow
from app.services.chat_archive import message_page


def _payload(count: int, start: int = 0) -> bytes:
    lines = [
        json.dumps({"type": "manifest", "schema": "lifelens-conversation-v1",
                    "platform": "synthetic"}, ensure_ascii=False),
        json.dumps({"type": "participant", "id": "me", "display_name": "本人"}, ensure_ascii=False),
        json.dumps({"type": "conversation", "id": "c-perf", "kind": "direct",
                    "title": "性能基准会话"}, ensure_ascii=False),
    ]
    for index in range(start, start + count):
        lines.append(json.dumps({
            "type": "message", "id": f"m-{index}", "conversation_id": "c-perf",
            "sender": "me", "occurred_at": "2026-01-01T10:00:00+08:00",
            "message_type": "text", "text": f"合成消息 {index} 用于本地解析基准。",
        }, ensure_ascii=False))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _percentile(values: list[float], ratio: float) -> float:
    ordered = sorted(values)
    position = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * ratio)))
    return round(ordered[position], 3)


async def benchmark_parser(total: int, batch: int) -> dict:
    durations: list[float] = []
    parsed = 0
    tracemalloc.start()
    started = time.perf_counter()
    for offset in range(0, total, batch):
        size = min(batch, total - offset)
        stream = io.BytesIO(_payload(size, offset))
        batch_started = time.perf_counter()
        sessions = parse("synthetic.jsonl", stream, ZoneInfo("Asia/Shanghai"))
        durations.append((time.perf_counter() - batch_started) * 1000)
        parsed += sum(len(session.messages) for session in sessions)
    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "messages": parsed,
        "batches": len(durations),
        "batch_size": batch,
        "total_seconds": round(elapsed, 3),
        "messages_per_second": round(parsed / elapsed, 1) if elapsed else 0,
        "batch_p50_ms": _percentile(durations, 0.5),
        "batch_p95_ms": _percentile(durations, 0.95),
        "peak_traced_bytes": peak,
    }


async def benchmark_pagination(total: int, samples: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="lifelens-perf-") as directory:
        engine = create_async_engine(f"sqlite+aiosqlite:///{directory}/perf.db")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as db:
            session = ChatArchiveSession(
                id=str(uuid4()), user_id="perf-owner", account="synthetic",
                source_key="perf-session", title="性能基准会话", kind="direct",
                platform="synthetic", participants={}, self_sender="me",
                identity_revision=1, account_id=None, account_uuid=None,
                source_generation=1, revision=1,
            )
            db.add(session)
            await db.flush()
            db.add_all([
                ChatArchiveMessage(
                    id=str(uuid4()), session_id=session.id, source_key=f"perf-{index}",
                    sender="me", sender_name="本人",
                    occurred_at=datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
                    text=f"合成消息 {index}", kind="text", stable_id=True,
                    content_hash=f"hash-{index}", external_id=None, reply_to=None,
                    format="synthetic", format_version="v1", forgotten=False,
                    source_version="1", subject="self", account_id=None,
                )
                for index in range(total)
            ])
            await db.commit()
        durations: list[float] = []
        async with factory() as db:
            session = (await db.scalars(
                select(ChatArchiveSession).where(
                    ChatArchiveSession.user_id == "perf-owner"
                )
            )).one()
            window = ChatWindow(since=None, until=None, include_undated=True)
            for index in range(samples):
                offset = (index * 37) % max(1, total - 20)
                started = time.perf_counter()
                await message_page(
                    db, session, window, "Asia/Shanghai",
                    offset=offset, limit=20,
                )
                durations.append((time.perf_counter() - started) * 1000)
        await engine.dispose()
    return {
        "messages": total,
        "samples": samples,
        "page_size": 20,
        "p50_ms": _percentile(durations, 0.5),
        "p95_ms": _percentile(durations, 0.95),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--messages", type=int, default=100_000)
    parser.add_argument("--batch", type=int, default=10_000)
    parser.add_argument("--db-messages", type=int, default=10_000)
    parser.add_argument("--samples", type=int, default=30)
    parser.add_argument(
        "--output", type=Path, default=Path("backend/.artifacts/q08-performance.json")
    )
    args = parser.parse_args()
    if args.batch < 1 or args.messages < args.batch or args.db_messages < 20:
        raise SystemExit("参数无效：messages >= batch >= 1 且 db-messages >= 20")

    import asyncio

    report = {
        "scenario": "M4/Q08 local synthetic benchmark",
        "generated_at": datetime.now(UTC).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "processor": platform.processor(),
            "synthetic_data": True,
            "model_called": False,
        },
        "parser": asyncio.run(benchmark_parser(args.messages, args.batch)),
        "pagination": asyncio.run(benchmark_pagination(args.db_messages, args.samples)),
        "limits": [
            "峰值内存为 Python tracemalloc 分配量，不含 Native/模型运行时。",
            "分页基准使用 SQLite 合成语料；100k 消息数据库分页与 PostgreSQL 需在真实环境复测。",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
