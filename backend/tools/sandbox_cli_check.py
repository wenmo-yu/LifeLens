"""Run the real agent CLI inside the AppContainer and read its JSONL handshake."""

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.runtime import sandbox  # noqa: E402

ROOT = Path(os.environ["LOCALAPPDATA"]) / "LifeLens" / "agent-runtime"


async def main() -> int:
    python = ROOT / "python" / "python.exe"
    backend = ROOT / "backend"
    env = {
        "PYTHONPATH": os.pathsep.join([str(backend), str(ROOT / "site-packages")]),
        "PYTHONUNBUFFERED": "1",
    }
    proc = await sandbox.popen(
        [str(python), "-m", "app.runtime.agent.cli", "--warm"],
        cwd=backend,
        env=env,
    )
    try:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=120)
        print("raw:", line.decode("utf-8", "replace").strip()[:400])
        frame = json.loads(line.decode("utf-8", "strict"))
        print("kind:", frame.get("kind"), "protocol:", frame.get("protocol"))
        ok = frame.get("kind") == "runtime.ready"
    except Exception as exc:
        err = await asyncio.wait_for(proc.stderr.read(), timeout=30)
        print("FAILED", type(exc).__name__, exc)
        print("stderr:", err.decode("utf-8", "replace")[-1500:])
        ok = False
    finally:
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=10)
        except TimeoutError:
            pass
        proc.close()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
