"""Lifecycle helpers that stay platform-neutral: locks, spawner, health, entry."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.database import Base, build_engine
from app.runtime.daemon import lifecycle, model_settings
from app.runtime.daemon.lifecycle import (
    DaemonConfig,
    ProcessTree,
    SingleInstance,
    build_spawner,
    probe_health,
    run_daemon,
    wait_ready,
)
from app.runtime.daemon.private_session import prepare
from app.runtime.daemon.supervisor import Role
from app.security.auth import verify_access_token


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI requires the Windows identity")
def test_installed_model_configuration_uses_current_windows_identity(tmp_path):
    blob = tmp_path / "model.dpapi"
    settings = model_settings.DesktopModelSettings(
        provider="openai_compatible",
        base_url="https://example.invalid/v1",
        model="synthetic-model",
        api_key="synthetic-key",
    )
    model_settings.save(blob, settings)
    assert b"synthetic-key" not in blob.read_bytes()
    assert model_settings.load(blob).environment()["AI_API_KEY"] == "synthetic-key"
    model_settings.save(blob, model_settings.DesktopModelSettings())
    assert model_settings.load(blob).environment()["AGENT_MODEL_PROVIDER"] == "demo"


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI requires the Windows identity")
async def test_private_desktop_reuses_instance_identity_and_token(tmp_path, monkeypatch):
    for key in (
        "AUTH_MODE", "AUTH_TOKEN_PEPPER", "AUTH_TOKEN_LIFETIME_HOURS",
        "AUTH_REGISTRATION_ENABLED", "AUTH_TOKEN_PREVIOUS_PEPPER", "MCP_AUTH_MODE", "APP_ENV",
    ):
        monkeypatch.setenv(key, "")
    url = f"sqlite+aiosqlite:///{(tmp_path / 'desktop.db').as_posix()}"
    engine = build_engine(url)
    session_file = tmp_path / "lifelens-desktop-session.dpapi"
    env = {"DATABASE_URL": url}
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await prepare(session_file, env)
        identity = json.loads(model_settings._dpapi(session_file.read_bytes(), encrypt=False))
        assert identity["token"].encode() not in session_file.read_bytes()
        assert env["AUTH_MODE"] == "required"
        assert env["AUTH_REGISTRATION_ENABLED"] == "false"
        assert len(identity["pepper"]) >= 48
        async with async_sessionmaker(engine)() as session:
            token = await verify_access_token(session, identity["token"])
            assert token.user_id == env["DESKTOP_USER_ID"]
        legacy = session_file.with_suffix(".json")
        legacy.write_text(json.dumps(identity), encoding="utf-8")
        session_file.unlink()
        await prepare(session_file, env)
        migrated = json.loads(model_settings._dpapi(session_file.read_bytes(), encrypt=False))
        assert migrated == identity
        assert not legacy.exists()
    finally:
        await engine.dispose()
        get_settings.cache_clear()


def test_single_instance_is_exclusive_until_released(tmp_path, monkeypatch):
    monkeypatch.setattr(lifecycle.tempfile, "gettempdir", lambda: str(tmp_path))
    first = SingleInstance(name="careerlens-test-lock")
    second = SingleInstance(name="careerlens-test-lock")

    assert first.acquire() is True
    assert second.acquire() is False

    first.release()
    assert second.acquire() is True
    second.release()


def test_release_without_acquire_is_safe():
    lock = SingleInstance(name="careerlens-test-unused")
    lock.release()
    assert lock._handle is None


def test_process_tree_is_a_noop_outside_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    tree = ProcessTree()
    assert tree.attach() is False
    tree.close()


def test_build_spawner_passes_role_flag_and_base_env(monkeypatch):
    captured: dict[str, object] = {}

    class FakePopen:
        def __init__(self, args, **kwargs):
            captured["args"] = args
            captured["env"] = kwargs["env"]

    monkeypatch.setattr(lifecycle.subprocess, "Popen", FakePopen)
    spawner = build_spawner(DaemonConfig(api_exe="C:/app/probe.exe", base_env={"A": "1"}))
    spawner(Role("api", "LIFELENS_SERVE"))

    assert captured["args"] == ["C:/app/probe.exe"]
    env = captured["env"]
    assert env["LIFELENS_SERVE"] == "1"
    assert env["A"] == "1"


def test_source_spawner_uses_one_interpreter_for_api_worker_and_scheduler(monkeypatch):
    commands = []

    def fake_popen(args, **options):
        commands.append(args)
        assert options["env"]["AGENT_API_BASE"] == lifecycle.DESKTOP_API_BASE

    monkeypatch.setattr(lifecycle.subprocess, "Popen", fake_popen)
    spawn = build_spawner(DaemonConfig(
        api_exe=None, base_env={"AGENT_API_BASE": lifecycle.DESKTOP_API_BASE},
    ))
    for role in lifecycle.SOURCE_ROLES:
        spawn(role)

    assert commands == [
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8223"],
        [sys.executable, "-m", "app.runtime.worker"],
        [sys.executable, "-m", "app.runtime.agent.scheduler"],
    ]


def test_probe_health_returns_true_on_200(monkeypatch):
    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    monkeypatch.setattr(lifecycle.urllib.request, "urlopen", lambda *_a, **_k: Response())
    assert probe_health("http://127.0.0.1:1/health/live") is True


def test_probe_health_returns_false_on_error(monkeypatch):
    def boom(*_args, **_kwargs):
        raise OSError("refused")

    monkeypatch.setattr(lifecycle.urllib.request, "urlopen", boom)
    assert probe_health("http://127.0.0.1:1/health/live") is False


def test_wait_ready_returns_immediately_when_healthy():
    assert wait_ready(lambda: True, timeout=5, sleep=lambda _s: None) is True


def test_wait_ready_times_out():
    clock = {"value": 0.0}

    def monotonic() -> float:
        clock["value"] += 1.0
        return clock["value"]

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(lifecycle.time, "monotonic", monotonic)
    try:
        assert wait_ready(lambda: False, timeout=2, sleep=lambda _s: None) is False
    finally:
        monkeypatch.undo()


def test_run_daemon_exits_three_when_instance_exists(monkeypatch, capsys):
    monkeypatch.setattr(SingleInstance, "acquire", lambda self: False)
    code = run_daemon(DaemonConfig(api_exe="unused"))
    assert code == 3
    assert "DAEMON_ALREADY_RUNNING" in capsys.readouterr().out


def test_spawn_uses_new_session_outside_windows(monkeypatch):
    captured: dict[str, object] = {}

    class FakePopen:
        def __init__(self, args, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    config = DaemonConfig(api_exe="app.exe")
    spawner = build_spawner(config)
    spawner(Role("worker", "LIFELENS_WORKER"))
    expected = sys.platform != "win32"
    assert captured["start_new_session"] is expected
