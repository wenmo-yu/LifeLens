"""M8 controlled MCP execution: namespaced calls pass admission, fail closed."""

import asyncio
import json
import re
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import Base, get_session
from app.main import app
from app.models.agent import AgentSession
from app.runtime.agent import mcp_connectors as connectors
from app.runtime.agent import mcp_execution


@pytest_asyncio.fixture
async def api():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, factory
    app.dependency_overrides.clear()
    await engine.dispose()


def test_is_mcp_tool():
    assert mcp_execution.is_mcp_tool("docs.search") is True
    assert mcp_execution.is_mcp_tool("search_evidence") is False
    assert mcp_execution.is_mcp_tool("9bad.tool") is False


@pytest.mark.asyncio
async def test_unregistered_namespace_is_denied(session_factory):
    async with session_factory() as session:
        decision = await mcp_execution.execute(
            session, user_id="u1", qualified_name="ghost.search"
        )
        assert decision.handled is True
        assert decision.ok is False
        assert decision.code == "connector_not_found"


@pytest.mark.asyncio
async def test_disabled_connector_is_denied(session_factory):
    async with session_factory() as session:
        await connectors.register(
            session, user_id="u1", workspace_id="default", namespace="docs",
            allowed_tools=["search"], required_scope="read",
        )
        decision = await mcp_execution.execute(
            session, user_id="u1", qualified_name="docs.search"
        )
        assert decision.ok is False
        assert decision.code == "connector_disabled"


@pytest.mark.asyncio
async def test_admitted_tool_without_launch_spec_fails_closed(session_factory):
    async with session_factory() as session:
        record = await connectors.register(
            session, user_id="u1", workspace_id="default", namespace="docs",
            allowed_tools=["search"], required_scope="read",
        )
        await connectors.set_state(session, user_id="u1", connector_id=record.id, state="enabled")
        decision = await mcp_execution.execute(
            session, user_id="u1", qualified_name="docs.search", caller_scopes={"read"}
        )
        assert decision.ok is False
        assert decision.code == "execution_unavailable"
        assert "launch command" in decision.message.lower()


@pytest.mark.asyncio
async def test_launch_spec_without_sandbox_is_denied(session_factory, monkeypatch):
    """Execution has no unsandboxed path, even with a reviewed launch spec."""

    monkeypatch.setattr(mcp_execution.sandbox, "supported", lambda: False)
    async with session_factory() as session:
        record = await connectors.register(
            session, user_id="u1", workspace_id="default", namespace="docs",
            allowed_tools=["search"], required_scope="read",
            launch_command=["python", "-m", "fixture_server"],
        )
        await connectors.set_state(session, user_id="u1", connector_id=record.id, state="enabled")
        decision = await mcp_execution.execute(
            session, user_id="u1", qualified_name="docs.search", caller_scopes={"read"}
        )
        assert decision.ok is False
        assert decision.code == "sandbox_unavailable"


@pytest.mark.asyncio
async def test_successful_call_returns_normalised_result(session_factory, monkeypatch):
    seen = {}

    async def fake_call(**kwargs):
        seen.update(kwargs)
        return {
            "content": [{"type": "text", "text": "found"}],
            "is_error": False,
            "dropped": 0,
            "truncated": False,
        }

    monkeypatch.setattr(mcp_execution.sandbox, "supported", lambda: True)
    monkeypatch.setattr(mcp_execution, "_call", fake_call)
    async with session_factory() as session:
        record = await connectors.register(
            session, user_id="u1", workspace_id="default", namespace="docs",
            allowed_tools=["search"], required_scope="read",
            launch_command=["python", "server.py"], launch_cwd="C:/runtime",
        )
        await connectors.set_state(session, user_id="u1", connector_id=record.id, state="enabled")
        decision = await mcp_execution.execute(
            session, user_id="u1", qualified_name="docs.search",
            arguments={"q": "cv"}, caller_scopes={"read"},
        )
    assert decision.ok is True
    assert decision.code == "ok"
    assert decision.result["content"][0]["text"] == "found"
    assert seen["tool"] == "search"
    assert seen["arguments"] == {"q": "cv"}
    assert seen["command"] == ["python", "server.py"]
    assert seen["cwd"] == "C:/runtime"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raised", "code"),
    [
        (mcp_execution.sandbox.SandboxUnavailable("no profile"), "sandbox_unavailable"),
        (mcp_execution.mcp_client.McpTimeout("slow"), "tool_timeout"),
        (
            mcp_execution.mcp_client.McpProtocolError("closed", "gone"),
            "tool_protocol_error",
        ),
        (FileNotFoundError("server"), "tool_failed"),
    ],
)
async def test_execution_failures_are_typed(session_factory, monkeypatch, raised, code):
    async def fake_call(**kwargs):
        raise raised

    monkeypatch.setattr(mcp_execution.sandbox, "supported", lambda: True)
    monkeypatch.setattr(mcp_execution, "_call", fake_call)
    async with session_factory() as session:
        record = await connectors.register(
            session, user_id="u1", workspace_id="default", namespace="docs",
            allowed_tools=["search"], required_scope="read",
            launch_command=["python", "server.py"],
        )
        await connectors.set_state(session, user_id="u1", connector_id=record.id, state="enabled")
        decision = await mcp_execution.execute(
            session, user_id="u1", qualified_name="docs.search", caller_scopes={"read"}
        )
    assert (decision.ok, decision.code) == (False, code)


@pytest.mark.asyncio
async def test_tool_reported_error_is_not_success(session_factory, monkeypatch):
    async def fake_call(**kwargs):
        return {"content": [], "is_error": True, "dropped": 0, "truncated": False}

    monkeypatch.setattr(mcp_execution.sandbox, "supported", lambda: True)
    monkeypatch.setattr(mcp_execution, "_call", fake_call)
    async with session_factory() as session:
        record = await connectors.register(
            session, user_id="u1", workspace_id="default", namespace="docs",
            allowed_tools=["search"], required_scope="read",
            launch_command=["python", "server.py"],
        )
        await connectors.set_state(session, user_id="u1", connector_id=record.id, state="enabled")
        decision = await mcp_execution.execute(
            session, user_id="u1", qualified_name="docs.search", caller_scopes={"read"}
        )
    assert decision.ok is False
    assert decision.code == "tool_error"
    assert decision.result is not None


@pytest.mark.asyncio
async def test_gateway_routes_namespaced_tool_through_admission(api):
    """The CLI gateway must not hand a namespaced MCP tool to built-in tools."""

    from app.runtime.agent import capability, store

    client, factory = api
    async with factory.begin() as session:
        record = await connectors.register(
            session, user_id="u1", workspace_id="default", namespace="docs",
            allowed_tools=["search"], required_scope="read",
        )
        await connectors.set_state(
            session, user_id="u1", connector_id=record.id, state="enabled"
        )
        # Use a plain built-in run (no role payload) for the capability handshake.
        session.add(
            AgentSession(id="sess-1", user_id="u1", title="t", workspace_id="default")
        )
        await session.flush()
        run = await store.submit_turn(
            session, user_id="u1", session_id="sess-1", text="x",
            token_id=None, request_key="mcp-gateway-1",
        )
        run_id = run[0].id
    async with factory.begin() as session:
        claim = await store.claim_agent_run(session, owner="scheduler", max_running=2)
        generation = await store.bind_generation(session, claim=claim)
    async with factory.begin() as session:
        await store.acknowledge(session, claim=claim, generation=generation, slot_id="slot-1")
    token = capability.issue(
        user_id="u1", session_id="sess-1", run_id=run_id,
        attempt=claim.attempt, runtime_generation=generation,
    )
    response = await client.post(
        "/internal/agent/tools/invoke",
        headers={"X-Agent-Capability": token},
        json={"name": "docs.search", "args": {}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "execution_unavailable"


@pytest.mark.asyncio
async def test_gateway_scopes_come_from_the_run_token(api):
    """A write-scoped token cannot widen itself to reach a manage connector."""

    from app.runtime.agent import capability, store
    from app.security.auth import create_access_token

    client, factory = api
    # create_access_token commits, so it must not run inside an open begin() block.
    async with factory() as session:
        access, _raw = await create_access_token(
            session, user_id="u1", name="writer", scopes=["write"]
        )
        token_id = access.id
    async with factory.begin() as session:
        record = await connectors.register(
            session, user_id="u1", workspace_id="default", namespace="docs",
            allowed_tools=["search"], required_scope="manage",
        )
        await connectors.set_state(
            session, user_id="u1", connector_id=record.id, state="enabled"
        )
        session.add(
            AgentSession(id="sess-2", user_id="u1", title="t", workspace_id="default")
        )
        await session.flush()
        run = await store.submit_turn(
            session, user_id="u1", session_id="sess-2", text="x",
            token_id=token_id, request_key="mcp-gateway-2",
        )
        run_id = run[0].id
    async with factory.begin() as session:
        claim = await store.claim_agent_run(session, owner="scheduler", max_running=2)
        generation = await store.bind_generation(session, claim=claim)
    async with factory.begin() as session:
        await store.acknowledge(session, claim=claim, generation=generation, slot_id="slot-1")
    token = capability.issue(
        user_id="u1", session_id="sess-2", run_id=run_id,
        attempt=claim.attempt, runtime_generation=generation,
    )
    response = await client.post(
        "/internal/agent/tools/invoke",
        headers={"X-Agent-Capability": token},
        json={"name": "docs.search", "args": {}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "scope_insufficient"


@pytest.mark.asyncio
async def test_gateway_passes_execution_result_to_the_cli(api, monkeypatch):
    """The trusted gateway must return the tool result, not just a verdict."""

    from app.runtime.agent import capability, store

    async def fake_call(**kwargs):
        return {
            "content": [{"type": "text", "text": kwargs["arguments"]["q"]}],
            "is_error": False,
            "dropped": 0,
            "truncated": False,
        }

    monkeypatch.setattr(mcp_execution.sandbox, "supported", lambda: True)
    monkeypatch.setattr(mcp_execution, "_call", fake_call)
    client, factory = api
    async with factory.begin() as session:
        record = await connectors.register(
            session, user_id="u1", workspace_id="default", namespace="docs",
            allowed_tools=["search"], required_scope="read",
            launch_command=["python", "server.py"],
        )
        await connectors.set_state(
            session, user_id="u1", connector_id=record.id, state="enabled"
        )
        session.add(
            AgentSession(id="sess-3", user_id="u1", title="t", workspace_id="default")
        )
        await session.flush()
        run = await store.submit_turn(
            session, user_id="u1", session_id="sess-3", text="x",
            token_id=None, request_key="mcp-gateway-3",
        )
        run_id = run[0].id
    async with factory.begin() as session:
        claim = await store.claim_agent_run(session, owner="scheduler", max_running=2)
        generation = await store.bind_generation(session, claim=claim)
    async with factory.begin() as session:
        await store.acknowledge(session, claim=claim, generation=generation, slot_id="slot-1")
    token = capability.issue(
        user_id="u1", session_id="sess-3", run_id=run_id,
        attempt=claim.attempt, runtime_generation=generation,
    )
    response = await client.post(
        "/internal/agent/tools/invoke",
        headers={"X-Agent-Capability": token},
        json={"name": "docs.search", "args": {"q": "hello"}},
    )
    assert response.status_code == 200
    body = response.json()
    assert (body["ok"], body["code"]) == (True, "ok")
    assert body["result"]["content"] == [{"type": "text", "text": "hello"}]


async def test_cli_round_trip_uses_registered_read_only_connector(api, monkeypatch):
    from app.runtime.agent import capability, cli, model, store

    client, factory = api
    created = await client.post("/api/v1/agent/mcp/connectors", json={
        "user_id": "u1", "namespace": "docs", "allowed_tools": ["lookup"],
        "launch_command": ["fixture"],
    })
    assert created.status_code == 201
    connector = created.json()["id"]
    enabled = await client.post(f"/api/v1/agent/mcp/connectors/{connector}/state", json={
        "user_id": "u1", "state": "enabled",
    })
    assert enabled.status_code == 200
    async with factory.begin() as session:
        record = await store.create_session(session, user_id="u1", title="Test")
        run, _ = await store.submit_turn(
            session, user_id="u1", session_id=record.id, text="Find the sample note",
            token_id=None, request_key="external-tool-run",
        )
        claim = await store.claim_agent_run(session, owner="test", max_running=1)
        generation = await store.bind_generation(session, claim=claim)
        await store.acknowledge(session, claim=claim, generation=generation, slot_id="test")

    token = capability.issue(
        user_id="u1", session_id=record.id, run_id=run.id,
        attempt=claim.attempt, runtime_generation=generation,
    )
    headers = {"X-Agent-Capability": token}
    tool_names = []

    async def mock_model(messages, offered, **_):
        external = next(tool for tool in offered if "docs.lookup" in tool["description"])
        assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", external["name"])
        tool_names.append(external["name"])
        if messages[-1]["role"] == "tool":
            assert "Reference found" in messages[-1]["content"]
            yield {"type": "delta", "text": "I found the sample note."}
            yield {"type": "done", "stop_reason": "completed"}
        else:
            yield {
                "type": "tool_call", "id": "call1", "name": external["name"], "args": {"q": "note"},
            }
            yield {"type": "done", "stop_reason": "tool_calls"}

    call = AsyncMock(return_value={"content": [{"type": "text", "text": "Reference found"}]})
    monkeypatch.setattr(mcp_execution.sandbox, "supported", lambda: True)
    monkeypatch.setattr(mcp_execution, "_call", call)
    monkeypatch.setattr(model, "stream_provider", mock_model)
    output = Mock()
    monkeypatch.setattr(cli, "emit", output)
    loop = asyncio.get_running_loop()

    class Gateway:
        async def stream_model(self, messages, tools):
            response = await client.post("/internal/agent/model/complete", headers=headers, json={
                "messages": messages, "tools": tools,
            })
            response.raise_for_status()
            return [
                json.loads(line[6:]) for line in response.text.splitlines()
                if line.startswith("data: ") and line != "data: [DONE]"
            ]

        def tool(self, name, args):
            result = asyncio.run_coroutine_threadsafe(client.post(
                "/internal/agent/tools/invoke", headers=headers, json={"name": name, "args": args},
            ), loop).result(timeout=5)
            return result.json()

    await cli.run_turn({"run_id": run.id}, [{"role": "user", "content": "Lookup note"}], Gateway())
    assert output.call_args.args[:2] == ("run.settled", {
        "stop_reason": "completed",
        "message": {"text": "I found the sample note.", "citations": []},
        "usage": {"input_tokens": 0, "output_tokens": 0},
        "turns": 2,
    })
    assert call.await_args.kwargs["tool"] == "lookup"
    assert call.await_args.kwargs["arguments"] == {"q": "note"}
    await client.post(f"/api/v1/agent/mcp/connectors/{connector}/revoke", json={"user_id": "u1"})
    denied = await client.post("/internal/agent/tools/invoke", headers=headers, json={
        "name": tool_names[0], "args": {},
    })
    assert denied.json()["code"] == "tool_not_allowed"
    call.assert_awaited_once()


async def test_mcp_handshake_and_call_share_deadline(monkeypatch):
    async def delayed(*_):
        await asyncio.sleep(0.2)

    process = Mock(wait=AsyncMock())
    client = Mock(initialize=delayed, call_tool=AsyncMock(side_effect=delayed))
    monkeypatch.setattr(mcp_execution.sandbox, "popen", AsyncMock(return_value=process))
    monkeypatch.setattr(mcp_execution.mcp_client, "StdioMcpClient", lambda *_: client)
    with pytest.raises(mcp_execution.mcp_client.McpTimeout):
        await mcp_execution._call(
            command=["fixture"], cwd=None, tool="lookup", arguments={}, timeout=0.3,
        )
    client.call_tool.assert_awaited_once()
    process.terminate.assert_called_once()
    process.close.assert_called_once()


def test_recorded_sandbox_execution_evidence():
    """The committed evidence must describe a real container-side MCP call."""

    path = Path(__file__).resolve().parents[2] / "docs/evidence/mcp-sandbox-e2e.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["sandbox"]["mode"] == "appcontainer"
    assert report["sandbox"]["profile"] == "careerlens-agent"
    assert report["server"]["protocol"] == "MCP stdio JSON-RPC 2.0"
    calls = report["calls"]
    assert calls["success"]["ok"] is True
    assert calls["success"]["result"]["content"][0]["text"] == "hello from the container"
    assert calls["tool_error"]["code"] == "tool_error"
    assert calls["stale_digest"]["code"] == "config_digest_mismatch"
