"""Reproducible AppContainer end-to-end check for MCP tool execution.

Run from any working directory with the project venv::

    python tools/mcp_sandbox_e2e.py --confirm

Requires a staged runtime (``tools/sandbox_stage.py --confirm``). This script
refreshes only the ``app`` snapshot plus the fixture server; it never rebuilds
the interpreter or site-packages. On non-Windows hosts it exits 0 with a skip
message so CI can call it without platform guards.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from app.runtime import sandbox  # noqa: E402

FIXTURE_SOURCE = BACKEND / "tests" / "fixtures" / "mcp_stdio_server.py"
EVIDENCE = REPO / "backend" / ".artifacts" / "mcp-sandbox-e2e.json"


def _runtime_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "CareerLens" / "agent-runtime"


def _sync_app(root: Path) -> Path:
    shutil.copytree(
        BACKEND / "app",
        root / "backend" / "app",
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    fixture = root / "backend" / "mcp_fixture_server.py"
    shutil.copy2(FIXTURE_SOURCE, fixture)
    return fixture


async def _run(root: Path, fixture: Path) -> dict:
    os.environ["AGENT_SANDBOX"] = "appcontainer"
    os.environ["AGENT_SANDBOX_RUNTIME"] = str(root)
    os.environ["AGENT_MCP_TIMEOUT_SECONDS"] = "30"

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.database import Base
    from app.runtime.agent import mcp_connectors, mcp_execution

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        record = await mcp_connectors.register(
            session,
            user_id="e2e",
            workspace_id="default",
            namespace="fixture",
            allowed_tools=["echo", "boom"],
            required_scope="read",
            launch_command=[str(root / "python" / "python.exe"), "-u", str(fixture)],
            launch_cwd=str(root / "backend"),
        )
        await mcp_connectors.set_state(
            session, user_id="e2e", connector_id=record.id, state="enabled"
        )
        results = {}
        for key, name, arguments, digest in (
            ("success", "fixture.echo", {"text": "hello from the container"}, None),
            ("tool_error", "fixture.boom", {}, None),
            ("stale_digest", "fixture.echo", {"text": "x"}, "0" * 64),
        ):
            results[key] = await mcp_execution.execute(
                session,
                user_id="e2e",
                qualified_name=name,
                arguments=arguments,
                config_digest_supplied=digest or record.config_digest,
                caller_scopes={"read"},
            )
        digest = record.config_digest
    await engine.dispose()
    return {"results": results, "digest": digest}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true", help="write the evidence file")
    args = parser.parse_args(argv)
    if not sandbox.supported():
        print("skip: MCP sandbox execution is Windows-only")
        return 0
    root = _runtime_root()
    if not (root / "python" / "python.exe").exists():
        print(f"skip: staged runtime missing at {root}; run tools/sandbox_stage.py first")
        return 0

    fixture = _sync_app(root)
    sid = sandbox.ensure_profile(sandbox.PROFILE)
    outcome = asyncio.run(_run(root, fixture))
    success, error, stale = (
        outcome["results"]["success"],
        outcome["results"]["tool_error"],
        outcome["results"]["stale_digest"],
    )
    passed = (
        success.ok
        and success.result["content"][0]["text"] == "hello from the container"
        and not error.ok
        and error.code == "tool_error"
        and not stale.ok
        and stale.code == "config_digest_mismatch"
    )
    report = {
        "checked_at": datetime.now(UTC).isoformat(),
        "sandbox": {
            "mode": "appcontainer",
            "profile": sandbox.PROFILE,
            "sid": sid,
            "runtime": str(root),
        },
        "server": {
            "launcher": str(root / "python" / "python.exe"),
            "script": str(fixture),
            "protocol": "MCP stdio JSON-RPC 2.0",
        },
        "calls": {
            "success": {"ok": success.ok, "code": success.code, "result": success.result},
            "tool_error": {"ok": error.ok, "code": error.code},
            "stale_digest": {"ok": stale.ok, "code": stale.code},
        },
        "config_digest": outcome["digest"],
        "conclusion": (
            "A reviewed connector launched a JSON-RPC server inside the AppContainer, "
            "called one tool over stdio, returned text to the gateway, and rejected both "
            "a tool-reported error and a stale config digest."
        ),
        "passed": passed,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.confirm and passed:
        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        EVIDENCE.write_text(body, encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
