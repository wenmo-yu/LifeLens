"""Maintain the Windows user's local desktop identity across app restarts."""

import json
import os
import secrets
import tempfile
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.database import build_engine
from app.security.auth import account_was_deleted, create_access_token, verify_access_token

LOCAL_USER_ID = "demo-user"  # Keep the source preview's database owner on upgrade.


def _store(path: Path, payload: dict) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=".desktop-session-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


async def prepare(path: Path, base_env: dict[str, str]) -> None:
    current = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    pepper = current.get("pepper") or secrets.token_urlsafe(48)
    security = {
        "AUTH_MODE": "required",
        "AUTH_TOKEN_PEPPER": pepper,
        "AUTH_TOKEN_LIFETIME_HOURS": "720",
        "AUTH_REGISTRATION_ENABLED": "false",
        "AUTH_TOKEN_PREVIOUS_PEPPER": "",
        "MCP_AUTH_MODE": "required",
        "APP_ENV": "development",
    }
    base_env.update(security)
    os.environ.update(security)
    get_settings.cache_clear()
    engine = build_engine(base_env["DATABASE_URL"])
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            token = str(current.get("token") or "")
            user_id = str(current.get("user_id") or LOCAL_USER_ID)
            if await account_was_deleted(session, user_id):
                user_id = "local-" + secrets.token_hex(12)
            existing = await verify_access_token(session, token) if token else None
            if existing is None or existing.user_id != user_id:
                _, token = await create_access_token(
                    session, user_id=user_id, name="Windows desktop",
                    scopes=["read", "write", "manage", "export", "delete"],
                )
                _store(path, {"user_id": user_id, "token": token, "pepper": pepper})
            base_env["DESKTOP_USER_ID"] = user_id
    finally:
        await engine.dispose()
