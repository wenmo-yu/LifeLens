"""Stage a self-contained, container-readable agent runtime.

Why not a venv: a venv's ``python.exe`` still loads its base interpreter. On this
machine the base lives behind ``C:/Users/<user>/.workbuddy`` → ``D:/work/workbuddy``
(a junction), and the AppContainer cannot traverse ``D:/work``. So the stage copies
the interpreter itself, plus ``site-packages`` and the app, and runs with
``PYTHONPATH`` instead of a virtualenv.

Layout::

    %LOCALAPPDATA%/CareerLens/agent-runtime/
        python/          # copy of the base interpreter (python.exe + DLLs + Lib)
        site-packages/   # copy of the dev venv's site-packages
        backend/         # app package + pyproject.toml

Usage::

    python tools/sandbox_stage.py --confirm
    python tools/sandbox_stage.py --confirm --verify-only
    python tools/sandbox_stage.py --confirm --grant-loopback   # needs admin

The grant is ``(OI)(CI)(RX)`` on the three staged directories; it is a one-time
cost (~14k files) and is skipped when the ACE is already present.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.runtime import sandbox  # noqa: E402

IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", "tests", ".ruff_cache")


def default_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "CareerLens" / "agent-runtime"


def _replaceable(path: Path) -> None:
    """Move an existing directory aside instead of deleting it.

    A 12k-file rmtree trips the host's safe-delete guard and takes minutes; a
    rename is instant and the caller can clean up later.
    """

    if path.exists():
        path.replace(path.with_name(f"{path.name}.previous-{int(time.time())}"))


def stage(root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    python_dir = root / "python"
    site_dir = root / "site-packages"
    backend_copy = root / "backend"

    _replaceable(python_dir)
    shutil.copytree(Path(sys.base_prefix), python_dir)

    _replaceable(site_dir)
    shutil.copytree(Path(sys.prefix) / "Lib" / "site-packages", site_dir)

    _replaceable(backend_copy)
    backend_copy.mkdir()
    shutil.copytree(BACKEND / "app", backend_copy / "app", ignore=IGNORE)
    shutil.copy2(BACKEND / "pyproject.toml", backend_copy / "pyproject.toml")
    return {
        "root": str(root),
        "python": str(python_dir / "python.exe"),
        "site_packages": str(site_dir),
        "backend": str(backend_copy),
    }


def _env(staged: dict) -> dict:
    return {
        "PYTHONPATH": os.pathsep.join([staged["backend"], staged["site_packages"]]),
        "PYTHONUNBUFFERED": "1",
    }


def verify(staged: dict) -> dict:
    import asyncio

    sid = sandbox.ensure_profile()
    targets = (
        Path(staged["python"]).parent,
        Path(staged["site_packages"]),
        Path(staged["backend"]),
    )
    for path in targets:
        if not sandbox.has_grant(path, sid):
            sandbox.grant(path, sid, permissions="(OI)(CI)(RX)")

    async def run() -> dict:
        proc = await sandbox.popen(
            [
                staged["python"],
                "-c",
                "import app.runtime.agent.cli as m, httpx; print('staged-ok', m.__name__)",
            ],
            cwd=Path(staged["backend"]),
            env=_env(staged),
        )
        out = await asyncio.wait_for(proc.stdout.read(), timeout=180)
        err = await asyncio.wait_for(proc.stderr.read(), timeout=180)
        code = await asyncio.wait_for(proc.wait(), timeout=180)
        proc.close()
        return {
            "ok": code == 0 and b"staged-ok" in out,
            "exit_code": code,
            "stdout": out.decode("utf-8", "replace")[:400],
            "stderr": err.decode("utf-8", "replace")[-1200:],
        }

    return asyncio.run(run())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--root", default=None)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument(
        "--grant-loopback",
        action="store_true",
        help="also exempt this container SID from loopback isolation (needs admin)",
    )
    args = parser.parse_args(argv)
    if not args.confirm:
        print("refusing to copy/stage without --confirm", file=sys.stderr)
        return 2
    if not sandbox.supported():
        print(json.dumps({"supported": False, "reason": "windows_only"}))
        return 2

    root = Path(args.root) if args.root else default_root()
    staged = (
        {
            "root": str(root),
            "python": str(root / "python" / "python.exe"),
            "site_packages": str(root / "site-packages"),
            "backend": str(root / "backend"),
        }
        if args.verify_only
        else stage(root)
    )
    if args.grant_loopback:
        sandbox.loopback_exempt(sandbox.ensure_profile())
    report = verify(staged)
    print(json.dumps({"staged": staged, "verify": report}, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
