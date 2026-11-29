"""End-to-end check: API + scheduler on the host, agent CLI inside AppContainer.

This is the acceptance script for ADR 0031. It starts real processes against a
throwaway SQLite database, submits one turn and asserts the run settles
``succeeded``, so the sandboxed CLI must have reached the trusted gateway over
loopback and persisted a message.

Requirements, in order:

1. ``python tools/sandbox_stage.py --confirm --grant-loopback`` (once, elevated:
   the loopback exemption needs admin).
2. ``python tools/sandbox_e2e.py --confirm`` (elevated for the same reason).

Artifacts are written under ``backend/`` and removed on success unless
``--keep`` is passed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("LOCALAPPDATA", "")) / "CareerLens" / "agent-runtime"
PORT = 8123
BASE = f"http://127.0.0.1:{PORT}/api/v1"


def api_env(staged: Path) -> dict:
    env = dict(os.environ)
    env.update(
        {
            "DATABASE_URL": "sqlite+aiosqlite:///./sandbox-e2e.db",
            "AUTO_CREATE_SCHEMA": "true",
            "AUTH_MODE": "disabled",
            "RETRIEVAL_BACKEND": "local",
            "CHECKPOINT_BACKEND": "memory",
            "AI_PROVIDER": "demo",
            "AGENT_MODEL_PROVIDER": "demo",
            "AGENT_RUNTIME_ENABLED": "true",
            "AGENT_SANDBOX": "appcontainer",
            "AGENT_SANDBOX_RUNTIME": str(staged),
            "AGENT_API_BASE": f"http://127.0.0.1:{PORT}",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def discard(path: Path) -> None:
    """Best-effort cleanup: a locked or guard-blocked file must not fail the run."""

    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def call(method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        BASE + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read() or b"{}")


def wait_ready(timeout: float = 90) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health/live", timeout=2):
                return True
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            time.sleep(1)
    return False


def run_once(staged: Path, user: str) -> dict:
    session = call("POST", "/agent/sessions", {"user_id": user, "title": "容器内跑一轮"})
    turn = call(
        "POST",
        f"/agent/sessions/{session['id']}/runs",
        {"user_id": user, "text": "你好，简单介绍一下你自己。"},
    )
    run_id = turn.get("id")
    state: dict = {}
    for _ in range(120):
        state = call("GET", f"/runs/{run_id}?user_id={user}")
        if state.get("status") in {"succeeded", "failed", "cancelled"}:
            break
        time.sleep(1)
    messages = call("GET", f"/agent/sessions/{session['id']}/messages?user_id={user}")
    return {
        "session_id": session["id"],
        "run_id": run_id,
        "status": state.get("status"),
        "error_code": state.get("error_code"),
        "messages": [{"role": item["role"], "chars": len(item["content"])} for item in messages],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--user", default="sandbox-e2e")
    args = parser.parse_args(argv)
    if not args.confirm:
        print("refusing to start processes without --confirm", file=sys.stderr)
        return 2
    if not (ROOT / "python" / "python.exe").exists():
        print(f"staged runtime missing at {ROOT}; run tools/sandbox_stage.py first")
        return 2

    db = BACKEND / "sandbox-e2e.db"
    for path in (db, Path(f"{db}-wal"), Path(f"{db}-shm")):
        discard(path)
    env = api_env(ROOT)
    api_log = (BACKEND / "sandbox-e2e-api.log").open("w", encoding="utf-8")
    sched_log = (BACKEND / "sandbox-e2e-scheduler.log").open("w", encoding="utf-8")
    uvicorn = ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)]
    api = subprocess.Popen(
        [sys.executable, *uvicorn],
        cwd=BACKEND,
        env=env,
        stdout=api_log,
        stderr=subprocess.STDOUT,
    )
    scheduler = None
    try:
        if not wait_ready():
            print("API did not become ready; see sandbox-e2e-api.log")
            return 1
        scheduler = subprocess.Popen(
            [sys.executable, "-m", "app.runtime.agent.scheduler"],
            cwd=BACKEND,
            env=env,
            stdout=sched_log,
            stderr=subprocess.STDOUT,
        )
        time.sleep(6)
        result = run_once(ROOT, args.user)
        result["ok"] = result["status"] == "succeeded"
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    finally:
        for proc in (scheduler, api):
            if proc is not None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
        api_log.close()
        sched_log.close()
        if not args.keep:
            for path in (
                db,
                Path(f"{db}-wal"),
                Path(f"{db}-shm"),
                BACKEND / "sandbox-e2e-api.log",
                BACKEND / "sandbox-e2e-scheduler.log",
            ):
                discard(path)


if __name__ == "__main__":
    raise SystemExit(main())
