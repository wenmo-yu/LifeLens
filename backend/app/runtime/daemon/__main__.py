"""Start the supervised local services from source or a packaged backend."""

from __future__ import annotations

import argparse
from pathlib import Path

from .lifecycle import DESKTOP_API_BASE, DESKTOP_PORT, DaemonConfig, run_daemon


def main() -> int:
    parser = argparse.ArgumentParser(description="LifeLens user-level daemon")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--api-exe", help="packaged backend executable")
    mode.add_argument("--source", action="store_true", help="supervise the Python source runtime")
    parser.add_argument(
        "--data-dir", type=Path, help="local SQLite and logs directory for --source",
    )
    parser.add_argument("--frontend-dir", type=Path, help="Next.js static export for --source")
    parser.add_argument("--private", action="store_true", help="require the local desktop token")
    parser.add_argument(
        "--sandbox-runtime", type=Path, help="installed Agent runtime resource path",
    )
    parser.add_argument("--pipe", default=None, help="override the control pipe name")
    parser.add_argument("--health-url", default=None, help="override the health endpoint")
    args = parser.parse_args()

    if args.source and (args.data_dir is None or args.health_url):
        parser.error(f"--source requires --data-dir and uses fixed port {DESKTOP_PORT}")
    if args.source and not args.private and args.frontend_dir is None:
        parser.error("Source previews require --frontend-dir")
    if not args.source and (args.data_dir or args.frontend_dir or args.private):
        parser.error("--data-dir and --frontend-dir require --source")
    if args.sandbox_runtime is not None and not (args.source and args.private):
        parser.error("--sandbox-runtime requires installed private mode")
    config = DaemonConfig(api_exe=args.api_exe)
    if args.pipe:
        config.pipe_name = args.pipe
    if args.health_url:
        config.health_url = args.health_url
    if args.source:
        frontend = args.frontend_dir.resolve() if args.frontend_dir else None
        if frontend and not (
            (frontend / "index.html").is_file() and (frontend / "_next").is_dir()
        ):
            parser.error("--frontend-dir must point to the Next.js desktop export")
        data_dir = args.data_dir.resolve()
        data_dir.mkdir(parents=True, exist_ok=True)
        session_file = data_dir / "lifelens-desktop-session.dpapi"
        demo_marker = data_dir / ".lifelens-demo"
        if args.private and demo_marker.exists():
            parser.error("Private mode requires a data directory separate from Demo")
        private_identity_exists = (
            session_file.exists() or session_file.with_suffix(".json").exists()
        )
        if not args.private and private_identity_exists:
            parser.error("Demo mode requires a separate data directory")
        if not args.private:
            demo_marker.touch()
        if args.private:
            config.local_session_file = session_file
            if args.sandbox_runtime is not None:
                config.sandbox_runtime = args.sandbox_runtime.resolve()
        config.base_env = {
            "DESKTOP_FRONTEND_DIR": str(frontend) if frontend else "",
            "DATABASE_URL": f"sqlite+aiosqlite:///{(data_dir / 'lifelens.sqlite3').as_posix()}",
            "AUTO_CREATE_SCHEMA": "false",
            "RETRIEVAL_BACKEND": "local",
            "CHECKPOINT_BACKEND": "memory",
            "CORS_ORIGINS": "http://tauri.localhost,tauri://localhost",
            "AGENT_RUNTIME_ENABLED": "true",
            "AGENT_API_BASE": DESKTOP_API_BASE,
            "LOG_DIR": str(data_dir / "logs"),
        }
    return run_daemon(config)


if __name__ == "__main__":
    raise SystemExit(main())
