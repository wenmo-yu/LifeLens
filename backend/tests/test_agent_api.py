import asyncio
import json
from dataclasses import replace

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import undefer

from app.api.routes import agent as agent_routes
from app.api.routes import agent_internal
from app.core.config import get_settings
from app.core.database import Base, get_session
from app.main import app
from app.models.agent import (
    AgentApproval,
    AgentArtifact,
    AgentMessage,
    AgentRuntimeSlot,
    AgentSession,
    AgentToolLedger,
    AgentToolResult,
)
from app.models.career_report import CareerReport
from app.models.evidence import Evidence
from app.models.heartbeat import RuntimeHeartbeat
from app.models.mcp_connector import AgentMcpConnector
from app.models.multi import AgentTask, AgentTaskBudgetUse, AgentTeamMessage
from app.models.notification import AgentNotificationRead
from app.models.profile import ProfileBuildState, ProfileItem
from app.models.role import AgentRole
from app.models.run import AgentRun, RunEvent
from app.models.schedule import AgentSchedule, AgentScheduleOccurrence
from app.runtime import heartbeat
from app.runtime.agent import capability, cli, context, model, multi, store, tools
from app.runtime.agent.scheduler import AgentScheduler
from app.services.jobs import analyze_job


@pytest_asyncio.fixture
async def agent_api(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with factory.begin() as session:
        await heartbeat.beat(session, "scheduler", "test-scheduler", dispatch_ok=True)
    settings = get_settings().model_copy(update={"agent_runtime_enabled": True})
    monkeypatch.setattr(agent_routes, "get_settings", lambda: settings)

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, factory
    app.dependency_overrides.clear()
    await engine.dispose()


async def test_unavailable_scheduler_rejects_new_turn_without_losing_idempotent_retry(agent_api):
    client, factory = agent_api
    session_id, run_id, _, _ = await create_turn(client, factory)
    async with factory.begin() as session:
        await session.execute(delete(RuntimeHeartbeat).where(RuntimeHeartbeat.role == "scheduler"))

    url = f"/api/v1/agent/sessions/{session_id}/runs"
    payload = {"user_id": "agent-user", "text": "Docker 证据"}
    replay = await client.post(url, json=payload, headers={"Idempotency-Key": "turn-1"})
    assert replay.status_code == 200
    assert replay.json()["id"] == run_id
    new = await client.post(url, json=payload, headers={"Idempotency-Key": "turn-2"})
    assert new.status_code == 503
    history = await client.get(
        f"/api/v1/agent/sessions/{session_id}/messages", params={"user_id": "agent-user"}
    )
    assert len(history.json()) == 1


async def test_required_sandbox_missing_blocks_new_turn_and_allows_replay(agent_api, monkeypatch):
    client, factory = agent_api
    session_id, run_id, _, _ = await create_turn(client, factory)
    settings = get_settings().model_copy(update={
        "agent_runtime_enabled": True, "agent_sandbox": "appcontainer",
        "agent_sandbox_runtime": "",
    })
    monkeypatch.setattr(agent_routes, "get_settings", lambda: settings)
    url = f"/api/v1/agent/sessions/{session_id}/runs"
    payload = {"user_id": "agent-user", "text": "Docker 证据"}
    new = await client.post(url, json=payload, headers={"Idempotency-Key": "sandbox-required"})
    assert new.status_code == 503
    assert "sandbox is unavailable" in new.json()["detail"]
    replay = await client.post(url, json=payload, headers={"Idempotency-Key": "turn-1"})
    assert replay.status_code == 200
    assert replay.json()["id"] == run_id


async def create_turn(
    client, factory, *, user="agent-user", text="Docker 证据", workspace="default",
):
    response = await client.post(
        "/api/v1/agent/sessions",
        json={"user_id": user, "title": "t", "workspace_id": workspace},
    )
    assert response.status_code == 201
    session_id = response.json()["id"]
    response = await client.post(
        f"/api/v1/agent/sessions/{session_id}/runs",
        json={"user_id": user, "text": text},
        headers={"Idempotency-Key": "turn-1"},
    )
    assert response.status_code == 202
    run = response.json()
    async with factory.begin() as session:
        claim = await store.claim_agent_run(session, owner="scheduler", max_running=2)
        generation = await store.bind_generation(session, claim=claim)
    async with factory.begin() as session:
        await store.acknowledge(
            session, claim=claim, generation=generation, slot_id="slot-1"
        )
    return session_id, run["id"], claim, generation


def _headers(claim, generation):
    return {"X-Agent-Capability": capability.issue(
        user_id=claim.user_id, session_id=claim.session_id, run_id=claim.run_id,
        attempt=claim.attempt, runtime_generation=generation, fencing_token=claim.fencing_token,
    )}


async def test_failed_write_and_delegation_share_durable_tool_budget(agent_api, monkeypatch):
    client, factory = agent_api
    settings = get_settings().model_copy(update={"agent_run_tool_calls": 2})
    monkeypatch.setattr(agent_internal, "get_settings", lambda: settings)
    _, run_id, claim, generation = await create_turn(client, factory)
    invoke = "/internal/agent/tools/invoke"
    headers = _headers(claim, generation)
    failure = await client.post(invoke, headers=headers, json={"name": "save_career_note"})
    assert failure.json()["code"] == "approval_required"
    failure = await client.post(invoke, headers=headers, json={"name": "delegate_experts"})
    assert not failure.json()["ok"] and failure.json()["code"] != "budget_exhausted"
    refusal = await client.post(invoke, headers=headers, json={"name": "get_profile"})
    assert refusal.json()["code"] == "budget_exhausted"
    async with factory() as db:
        run = await db.get(AgentRun, run_id, options=(undefer(AgentRun.payload),))
        assert run.payload["tool_calls_used"] == run.payload["tree_tool_calls_used"] == 2
        assert not list(await db.scalars(select(AgentArtifact)))


async def test_domain_jd_uses_compatible_api_and_shared_model_budget(agent_api, monkeypatch):
    client, factory = agent_api
    settings = get_settings().model_copy(update={
        "agent_model_provider": "openai_compatible", "agent_model_name": "fixture-model",
        "ai_base_url": "https://model.example.test/v1", "ai_api_key": "fixture",
        "agent_max_turns": 3,
    })
    monkeypatch.setattr(agent_internal, "get_settings", lambda: settings)
    jd = "Required: VHDL simulation and timing closure"
    calls = []

    def protocol(request):
        data = json.loads(request.content)
        calls.append(data)
        assert request.url.path == "/v1/chat/completions"
        assert data["model"] == "fixture-model" and jd in data["messages"][1]["content"]
        result = {"requirements": [{"name": "VHDL", "priority": "required", "quote": jd}]}
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps(result)}}],
            "usage": {"prompt_tokens": 31, "completion_tokens": 17},
        })

    original = agent_internal._DomainModel.__init__

    def use_fixture(instance, *args):
        original(instance, *args)
        instance.transport = httpx.MockTransport(protocol)

    monkeypatch.setattr(agent_internal._DomainModel, "__init__", use_fixture)
    _, run_id, claim, generation = await create_turn(client, factory)
    async with factory.begin() as db:
        run = await db.get(AgentRun, run_id, options=(undefer(AgentRun.payload),))
        run.payload = {**run.payload, "model_calls": 1, "model_inflight": True}
    args = {"name": "get_job_requirements", "args": {"jd_text": jd}}
    headers = _headers(claim, generation)
    first = await client.post("/internal/agent/tools/invoke", headers=headers, json=args)
    assert first.json()["result"]["requirements"][0]["name"] == "VHDL"
    assert first.json()["result"]["extraction"]["accepted"] == 1
    second = await client.post("/internal/agent/tools/invoke", headers=headers, json=args)
    assert second.json()["result"]["extraction"]["fallback_reason"] == "agent_run_budget"
    assert len(calls) == 1
    checkpoint = await client.post("/internal/agent/checkpoint", headers=headers, json={
        "next_turn": 1, "history": [{"role": "user", "content": jd}],
        "usage": {}, "citations": [],
    })
    assert checkpoint.status_code == 200, checkpoint.text

    async def final(messages, offered, **_):
        assert offered == [] and "最终答复" in messages[0]["content"]
        yield {"type": "delta", "text": "VHDL needs verification."}
        yield {"type": "done", "stop_reason": "completed", "usage_known": True,
               "usage": {"input_tokens": 22, "output_tokens": 7}}

    monkeypatch.setattr(model, "stream_provider", final)
    reply = await client.post("/internal/agent/model/complete", headers=headers, json={
        "messages": [{"role": "user", "content": jd}], "tools": [{"name": "get_job_requirements"}],
    })
    assert "VHDL needs verification." in reply.text
    async with factory.begin() as db:
        await store.settle(db, claim=claim, generation=generation, stop_reason="completed",
                           text="VHDL needs verification.", usage={"output_tokens": 7})
    async with factory() as db:
        run = await db.get(AgentRun, run_id, options=(undefer(AgentRun.payload),))
        assert run.result["usage"] == {"input_tokens": 53, "output_tokens": 24}


async def test_large_chinese_result_can_be_read_to_the_end(agent_api, monkeypatch):
    client, factory = agent_api
    session_id, _, claim, generation = await create_turn(client, factory)
    long_text = ('中𠮷"' * 10_000) + "结尾"
    result = {"sections": [{"long": long_text}], "test_payload": "a" * 1_050_000}

    async def fixture(*_args):
        return result

    name = "get_saved_job"
    monkeypatch.setitem(tools.TOOLS, name, replace(tools.TOOLS[name], handler=fixture))
    invoke = "/internal/agent/tools/invoke"
    headers = _headers(claim, generation)
    initial = await client.post(invoke, headers=headers, json={"name": name})
    ref = initial.json()["result_ref"]
    item = await client.post(invoke, headers=headers, json={
        "name": "read_tool_result", "args": {"result_id": ref, "section": "sections"},
    })
    assert item.json()["result"]["open_section"] == "/sections/0"
    assembled, offset = [], 0
    while offset is not None:
        response = await client.post(invoke, headers=headers, json={
            "name": "read_tool_result",
            "args": {"result_id": ref, "section": "/sections/0/long", "offset": offset},
        })
        page = response.json()["result"]
        assert page["offset"] == offset and context.result_size(page) <= 6000
        assert page["result_id"] == ref
        assembled.append(page["items"])
        offset = page["next_offset"]
    assert "".join(assembled) == long_text
    async with factory() as db:
        assert (await db.get(AgentToolResult, ref)).session_id == session_id
    monkeypatch.setattr(agent_internal, "MAX_STORED_TOOL_RESULT_BYTES", 10_000)
    overflow = await client.post(invoke, headers=headers, json={"name": name})
    assert overflow.json()["result_status"] == "storage_limit_exceeded"
    assert "result_ref" not in overflow.json()


async def test_cached_result_rechecks_current_role_tool_permissions(agent_api):
    client, factory = agent_api
    session_id, run_id, claim, generation = await create_turn(client, factory)
    allowed = ["get_job_requirements", "read_tool_result"]
    async with factory.begin() as db:
        role = AgentRole(
            user_id=claim.user_id, name="planner", template="career_coach", prompt="plan",
            tool_allowlist=allowed,
        )
        result = AgentToolResult(
            user_id=claim.user_id, session_id=session_id, run_id=run_id, input_epoch=0,
            tool="get_job_requirements", data={"requirements": [{"name": "fixture"}]},
        )
        db.add_all([role, result])
        await db.flush()
        run = await db.get(AgentRun, run_id, options=(undefer(AgentRun.payload),))
        run.payload = {**run.payload, "role": {"role_id": role.id, "tool_allowlist": allowed}}
    invoke = "/internal/agent/tools/invoke"
    headers = _headers(claim, generation)
    request = {
        "name": "read_tool_result", "args": {"result_id": result.id, "section": "requirements"},
    }
    assert (await client.post(invoke, headers=headers, json=request)).json()["ok"]
    async with factory.begin() as db:
        current = await db.get(AgentRole, role.id)
        current.tool_allowlist = ["read_tool_result"]
    denied = await client.post(invoke, headers=headers, json=request)
    assert denied.json()["code"] == "invalid_args"
    assert "fixture" not in denied.text


async def test_domain_generation_is_cancelled_on_lost_claim(agent_api, monkeypatch):
    client, factory = agent_api
    settings = get_settings().model_copy(update={"agent_model_provider": "openai_compatible"})
    monkeypatch.setattr(agent_internal, "get_settings", lambda: settings)
    started, closed = asyncio.Event(), asyncio.Event()

    async def silent(_provider, **_kwargs):
        started.set()
        try:
            await asyncio.Future()
        finally:
            closed.set()

    monkeypatch.setattr(agent_internal._DomainModel, "generate_json_with_usage", silent)
    _, run_id, claim, generation = await create_turn(client, factory)
    active = asyncio.create_task(client.post(
        "/internal/agent/tools/invoke", headers=_headers(claim, generation),
        json={"name": "get_job_requirements", "args": {"jd_text": "Python"}},
    ))
    try:
        await asyncio.wait_for(started.wait(), 2)
        cancelled = await client.post(f"/api/v1/runs/{run_id}/cancel",
                                      params={"user_id": claim.user_id})
        assert cancelled.status_code == 200
        assert (await asyncio.wait_for(active, 3)).status_code == 409
        assert closed.is_set()
    finally:
        active.cancel()
        await asyncio.gather(active, return_exceptions=True)


async def _private_agent_rows(factory, claim, secret):
    async with factory.begin() as db:
        identity = await db.get(AgentSession, claim.session_id)
        identity.context_memory = {"secret": secret}
        identity.title = secret
        evidence = Evidence(
            user_id=claim.user_id, source_type="self_statement", source_name="sample",
            content=secret,
        )
        note = AgentArtifact(
            user_id=claim.user_id, session_id=claim.session_id, run_id=claim.run_id,
            title=secret, content=secret,
        )
        root, children = await multi.create_team(
            db, user_id=claim.user_id, workspace_id="default", title=secret,
            inputs=[{"role": "researcher", "input": secret}], token_id=None,
        )
        child = children[0]
        db.add_all([
            evidence, note,
            AgentRuntimeSlot(slot_id="account-slot", session_id=claim.session_id,
                             run_id=claim.run_id, state="running"),
            AgentTeamMessage(team_id=root.team_id, task_id=None, message_key="sample",
                             payload={"text": secret}),
            AgentToolResult(user_id=claim.user_id, session_id=claim.session_id,
                            run_id=claim.run_id, input_epoch=0,
                            tool="get_evidence", data={"text": secret}),
        ])
        await db.flush()
        return evidence.id, note.id, child.id, root.team_id


async def test_evidence_delete_scrubs_public_history_notes_tasks_and_sse(agent_api):
    client, factory = agent_api
    secret = "删掉这份简历后应当清除的唯一内容"
    identity, run_id, claim, generation = await create_turn(client, factory, text=secret)
    other_identity, _, other, _ = await create_turn(client, factory, user="unrelated", text=secret)
    evidence_id, note_id, child_id, team_id = await _private_agent_rows(factory, claim, secret)
    async with factory.begin() as db:
        await store.append_event(
            db, claim=claim, generation=generation, kind="message.delta", data={"text": secret},
        )
    deleted = await client.delete(f"/api/v1/evidence/{evidence_id}")
    assert deleted.status_code == 200, deleted.text
    params = {"user_id": claim.user_id}
    history = await client.get(f"/api/v1/agent/sessions/{identity}/messages", params=params)
    assert history.status_code == 200 and secret not in history.text
    replay = await client.get(f"/api/v1/runs/{run_id}/stream", params=params)
    assert replay.status_code == 200 and "privacy.redacted" in replay.text
    assert secret not in replay.text
    note = await client.get(f"/api/v1/agent/artifacts/{note_id}", params=params)
    assert note.status_code == 404
    async with factory() as db:
        assert (await db.get(AgentRun, run_id)).status == "cancelled"
        child = await db.get(AgentTask, child_id)
        assert child.status == "cancelled" and child.input == "" and child.result == {}
        assert await db.scalar(select(AgentTeamMessage.id).where(
            AgentTeamMessage.team_id == team_id,
        )) is None
        assert await db.get(AgentSession, other_identity) is not None
        assert await db.scalar(select(AgentMessage.content).where(
            AgentMessage.run_id == other.run_id,
        )) == secret
    next_turn = await client.post(
        f"/api/v1/agent/sessions/{identity}/runs", json={**params, "text": "新一轮输入"},
        headers={"Idempotency-Key": "new-epoch"},
    )
    assert next_turn.status_code == 202, next_turn.text


async def test_account_delete_removes_agent_rows_and_bound_slot_cannot_reappear(agent_api):
    client, factory = agent_api
    identity, run_id, claim, generation = await create_turn(client, factory)
    await create_turn(client, factory, user="other-account")
    _, _, child_id, _ = await _private_agent_rows(factory, claim, "private")
    owned = {"user_id": claim.user_id}
    async with factory.begin() as db:
        db.add_all([
            AgentRole(**owned, name="personal", template="researcher", prompt="personal notes"),
            AgentApproval(**owned, run_id=run_id, invocation_id="approval", tool="save_career_note",
                          session_id=identity, args_digest="private"),
            AgentToolLedger(**owned, run_id=run_id, session_id=identity, invocation_id="approval",
                            tool="save_career_note", args_digest="private"),
            AgentMcpConnector(**owned, namespace="private", config_digest="private"),
            AgentNotificationRead(**owned, fact_key="private"),
            AgentSchedule(**owned, id="schedule", name="private", prompt="private",
                          interval_seconds=60, next_due=0),
            AgentScheduleOccurrence(**owned, schedule_id="schedule", run_id=run_id, due_at=0),
        ])
    deleted = await client.delete(f"/api/v1/privacy/{claim.user_id}")
    assert deleted.status_code == 200, deleted.text
    counts = deleted.json()["deleted_counts"]
    assert counts["agent_team_messages"] == counts["agent_task_budget_use"] == 1
    denied = await client.post("/internal/agent/tools/invoke", headers=_headers(claim, generation),
                               json={"name": "get_profile"})
    assert denied.status_code == 409
    scheduler = AgentScheduler(factory)
    slot = scheduler.pool.spawn("account-slot")
    slot.session_id, slot.run_id = identity, run_id
    await scheduler._persist_slot(slot)
    async with factory() as db:
        assert await db.get(AgentRuntimeSlot, "account-slot") is None
        assert await db.get(AgentTaskBudgetUse, child_id) is None
        assert await db.scalar(select(AgentTeamMessage.id)) is None
        for model_type in (
            AgentApproval, AgentArtifact, AgentMcpConnector, AgentMessage, AgentNotificationRead,
            AgentRole, AgentRun, AgentSchedule, AgentScheduleOccurrence, AgentSession, AgentTask,
            AgentToolLedger, AgentToolResult, RunEvent,
        ):
            remaining = await db.scalar(select(model_type).where(
                model_type.user_id == claim.user_id,
            ))
            assert remaining is None
        assert await db.scalar(select(AgentSession).where(AgentSession.user_id == "other-account"))


async def test_session_turn_and_history(agent_api):
    client, factory = agent_api
    session_id, run_id, _, _ = await create_turn(client, factory)

    response = await client.get(
        f"/api/v1/agent/sessions/{session_id}/messages", params={"user_id": "agent-user"}
    )
    assert response.status_code == 200
    messages = response.json()
    assert [(item["role"], item["content"]) for item in messages] == [
        ("user", "Docker 证据")
    ]

    response = await client.get(
        f"/api/v1/agent/sessions/{session_id}", params={"user_id": "agent-user"}
    )
    assert response.json()["head_revision"] == 1

    response = await client.get(
        f"/api/v1/agent/sessions/{session_id}", params={"user_id": "someone-else"}
    )
    assert response.status_code == 404

    response = await client.get(f"/api/v1/runs/{run_id}", params={"user_id": "agent-user"})
    assert response.json()["executor_kind"] == "agent"


async def test_internal_gateway_requires_a_matching_capability(agent_api):
    client, factory = agent_api
    _, run_id, claim, generation = await create_turn(client, factory)
    token = capability.issue(
        user_id=claim.user_id,
        session_id=claim.session_id,
        run_id=run_id,
        attempt=claim.attempt,
        runtime_generation=generation,
        fencing_token=claim.fencing_token,
    )
    body = {"messages": [{"role": "user", "content": "Docker"}], "tools": []}

    response = await client.post("/internal/agent/model/complete", json=body)
    assert response.status_code == 401

    response = await client.post(
        "/internal/agent/model/complete",
        json=body,
        headers={"X-Agent-Capability": token[:-3] + "abc"},
    )
    assert response.status_code == 401

    stale = capability.issue(
        user_id=claim.user_id,
        session_id=claim.session_id,
        run_id=run_id,
        attempt=claim.attempt + 1,
        runtime_generation=generation,
        fencing_token=claim.fencing_token,
    )
    response = await client.post(
        "/internal/agent/model/complete",
        json=body,
        headers={"X-Agent-Capability": stale},
    )
    assert response.status_code == 409


async def test_internal_model_streams_deltas_and_tool_calls(agent_api):
    client, factory = agent_api
    _, run_id, claim, generation = await create_turn(client, factory)
    token = capability.issue(
        user_id=claim.user_id,
        session_id=claim.session_id,
        run_id=run_id,
        attempt=claim.attempt,
        runtime_generation=generation,
        fencing_token=claim.fencing_token,
    )
    payload = {
        "messages": [{"role": "user", "content": "Docker 证据"}],
        "tools": [
            {"name": "search_evidence"},
            {"name": "not_registered"},
        ],
    }
    chunks = []
    async with client.stream(
        "POST",
        "/internal/agent/model/complete",
        json=payload,
        headers={"X-Agent-Capability": token},
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        async for text in response.aiter_text():
            chunks.append(text)
    body = "".join(chunks)
    assert '"type": "tool_call"' in body
    assert '"name": "search_evidence"' in body
    assert "[DONE]" in body

    repeated = await client.post(
        "/internal/agent/model/complete", json=payload, headers={"X-Agent-Capability": token},
    )
    assert repeated.status_code == 409


async def test_other_workspace_cannot_read_account_wide_business_tools(agent_api):
    client, factory = agent_api
    _, run_id, claim, generation = await create_turn(client, factory, workspace="files-only")
    token = capability.issue(
        user_id=claim.user_id, session_id=claim.session_id, run_id=run_id,
        attempt=claim.attempt, runtime_generation=generation, fencing_token=claim.fencing_token,
    )
    response = await client.post(
        "/internal/agent/tools/invoke",
        json={"name": "search_evidence", "args": {"query": "Docker"}},
        headers={"X-Agent-Capability": token},
    )
    assert response.json()["code"] == "tool_not_allowed"


async def test_model_checkpoint_preserves_usage_and_allows_the_next_call(agent_api, monkeypatch):
    client, factory = agent_api
    _, run_id, claim, generation = await create_turn(client, factory)
    token = capability.issue(
        user_id=claim.user_id, session_id=claim.session_id, run_id=run_id,
        attempt=claim.attempt, runtime_generation=generation, fencing_token=claim.fencing_token,
    )
    headers = {"X-Agent-Capability": token}

    async def stream(*_args, **_kwargs):
        yield {
            "type": "done", "stop_reason": "tool_calls", "usage_known": True,
            "usage": {"input_tokens": 4, "output_tokens": 3},
        }

    monkeypatch.setattr(model, "stream_provider", stream)
    body = {"messages": [{"role": "user", "content": "synthetic"}], "tools": []}
    response = await client.post("/internal/agent/model/complete", json=body, headers=headers)
    assert response.status_code == 200
    checkpoint = {"next_turn": 1, "history": [], "usage": {"output_tokens": 3}, "citations": []}
    response = await client.post("/internal/agent/checkpoint", json=checkpoint, headers=headers)
    assert response.status_code == 200
    stale = await client.post("/internal/agent/checkpoint", json=checkpoint, headers=headers)
    assert stale.status_code == 409
    response = await client.post("/internal/agent/model/complete", json=body, headers=headers)
    assert response.status_code == 200
    async with factory() as session:
        state = await session.scalar(select(AgentRun.payload).where(AgentRun.id == run_id))
        assert state["reserved_output_tokens"] == 6
        assert state["model_calls"] == 2
        assert state["continuation"]["checkpoint"]["usage"]["output_tokens"] == 3


async def test_cancelling_run_closes_a_silent_upstream_model(agent_api, monkeypatch):
    client, factory = agent_api
    _, run_id, claim, generation = await create_turn(client, factory)
    token = capability.issue(
        user_id=claim.user_id, session_id=claim.session_id, run_id=run_id,
        attempt=claim.attempt, runtime_generation=generation, fencing_token=claim.fencing_token,
    )
    started, closed = asyncio.Event(), asyncio.Event()

    async def stalled_stream(*_args, **_kwargs):
        try:
            started.set()
            yield {"type": "delta", "text": "partial response"}
            await asyncio.Event().wait()
        finally:
            closed.set()

    monkeypatch.setattr(model, "stream_provider", stalled_stream)
    request = asyncio.create_task(client.post(
        "/internal/agent/model/complete", headers={"X-Agent-Capability": token},
        json={"messages": [{"role": "user", "content": "synthetic"}]},
    ))
    try:
        await asyncio.wait_for(started.wait(), timeout=3)
        response = await client.post(
            f"/api/v1/runs/{run_id}/cancel", params={"user_id": claim.user_id},
        )
        assert response.json()["status"] == "cancelled"
        response = await asyncio.wait_for(request, timeout=3)
        assert "claim_lost" in response.text
        assert closed.is_set()
    finally:
        request.cancel()
        await asyncio.gather(request, return_exceptions=True)


async def test_bound_expert_can_update_only_its_team_mailbox(agent_api):
    client, factory = agent_api
    user = "expert-user"
    async with factory.begin() as session:
        parent, children = await multi.create_team(
            session, user_id=user, workspace_id="default", title="Synthetic team",
            inputs=[{"role": "researcher", "input": "Read career evidence"}], token_id=None,
        )
        child = children[0]
        claim = await store.claim_agent_run(session, owner="scheduler", max_running=1)
        generation = await store.bind_generation(session, claim=claim)
    token = capability.issue(
        user_id=user, session_id=child.session_id, run_id=child.run_id,
        attempt=claim.attempt, runtime_generation=generation, fencing_token=claim.fencing_token,
    )
    headers = {"X-Agent-Capability": token}
    invoke = "/internal/agent/tools/invoke"
    send = {"name": "send_team_update", "invocation_id": "update", "args": {"message": "Two facts"}}
    first = await client.post(invoke, json=send, headers=headers)
    assert first.json()["ok"] is True, first.text
    replay = await client.post(invoke, json=send, headers=headers)
    assert replay.json() == first.json()
    blocked = await client.post(invoke, headers=headers, json={"name": "write_workspace_file"})
    assert blocked.json()["code"] == "tool_not_allowed"
    await client.post(
        f"/api/v1/agent/teams/{parent.team_id}/messages",
        json={"user_id": user, "message_key": "broadcast", "payload": {"message": "Good"}},
    )
    inbox = await client.post(invoke, headers=headers, json={"name": "read_team_mail"})
    assert inbox.json()["result"] == {"messages": [{"message": "Good"}]}
    async with factory() as session:
        coordinator = await multi.read_mail(
            session, user_id=user, team_id=parent.team_id, recipient_task_id=parent.id,
        )
        assert {item.payload["message"] for item in coordinator} == {"Two facts", "Good"}


async def test_production_turn_delivers_paired_result_and_verified_citation(agent_api, monkeypatch):
    client, factory = agent_api
    _, run_id, claim, generation = await create_turn(client, factory)
    async with factory.begin() as session:
        session.add(Evidence(
            id="docker-fixture", user_id=claim.user_id, source_type="self_statement",
            source_name="Synthetic work", content="我用 Docker 部署服务。",
        ))
    token = capability.issue(
        user_id=claim.user_id, session_id=claim.session_id, run_id=run_id,
        attempt=claim.attempt, runtime_generation=generation, fencing_token=claim.fencing_token,
    )
    gateway = cli.Gateway("http://test", token, claim.session_id)
    monkeypatch.setattr(gateway, "_client", lambda **_kwargs: httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
        headers={"X-Agent-Capability": token},
    ))
    frames = []
    monkeypatch.setattr(
        cli, "emit", lambda kind, payload, **_kwargs: frames.append((kind, payload)),
    )
    await cli.run_turn(
        {"run_id": run_id}, [{"role": "user", "content": "Docker 证据"}], gateway,
    )
    kinds = [kind for kind, _ in frames]
    assert kinds.index("tool.completed") < kinds.index("message.delta")
    settled = frames[-1][1]
    assert settled["stop_reason"] == "completed"
    message = settled["message"]
    async with factory.begin() as session:
        run = await store.settle(
            session, claim=claim, generation=generation, stop_reason="completed",
            text=message["text"], citations=message["citations"],
        )
        assert run.status == "succeeded"
        [citation] = run.result["citations"]
        assert citation["evidence_id"] == "docker-fixture"
        assert citation["support"] == "exact_quote"


async def _saved_analysis(factory, user_id):
    quote = "我用 Docker 部署测试服务。"
    async with factory.begin() as session:
        session.add(Evidence(
            id="career-fixture", user_id=user_id, source_type="self_statement",
            source_name="Synthetic work", content=quote,
        ))
        session.add(ProfileItem(
            user_id=user_id, name="Docker", category="skill", level=3, confidence=0.95,
            evidence_ids=["career-fixture"],
        ))
        session.add(ProfileBuildState(
            user_id=user_id, evidence_revision=1, profile_revision=1,
            built_from_evidence_revision=1,
        ))
    async with factory() as session:
        analysis = await analyze_job(
            session, user_id=user_id, title="Platform role", jd_text="Required: Docker and SQL.",
            weekly_hours=5,
        )
        return analysis.id, quote


async def test_cli_recovers_bad_job_lookup_and_commits_verified_evidence(agent_api, monkeypatch):
    client, factory = agent_api
    _, run_id, claim, generation = await create_turn(client, factory)
    analysis_id, quote = await _saved_analysis(factory, claim.user_id)
    token = capability.issue(
        user_id=claim.user_id, session_id=claim.session_id, run_id=run_id,
        attempt=claim.attempt, runtime_generation=generation, fencing_token=claim.fencing_token,
    )
    gateway = cli.Gateway("http://test", token, claim.session_id)
    monkeypatch.setattr(gateway, "_client", lambda **_kwargs: httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
        headers={"X-Agent-Capability": token},
    ))
    frames = []
    monkeypatch.setattr(cli, "emit", lambda kind, payload, **_: frames.append((kind, payload)))

    async def upstream(messages, offered, **_):
        assert "get_job_analysis" in {tool["name"] for tool in offered}
        last = messages[-1]
        if last["role"] == "user":
            yield {
                "type": "tool_call", "id": "bad-lookup", "name": "get_job_analysis",
                "args": {"analysis_id": 10},
            }
        elif last["tool_call_id"] == "bad-lookup":
            assert "invalid_args" in last["content"]
            yield {
                "type": "tool_call", "id": "good-lookup", "name": "get_job_analysis",
                "args": {"analysis_id": analysis_id},
            }
        else:
            assert "career-fixture" in last["content"]
            yield {"type": "delta", "text": f"「{quote}」[Evidence: career-fixture]"}
            yield {"type": "done", "stop_reason": "completed"}
            return
        yield {"type": "done", "stop_reason": "tool_calls"}

    monkeypatch.setattr(model, "stream_provider", upstream)
    await cli.run_turn({"run_id": run_id}, [{"role": "user", "content": "复盘岗位"}], gateway)
    settled = frames[-1][1]
    assert settled["stop_reason"] == "completed"
    async with factory.begin() as session:
        run = await store.settle(
            session, claim=claim, generation=generation, stop_reason="completed",
            text=settled["message"]["text"], citations=settled["message"]["citations"],
        )
        assert run.result["citations"][0]["evidence_id"] == "career-fixture"
        assert run.result["estimated_input_tokens"] > 0


@pytest.mark.parametrize("remote", [False, True])
async def test_report_draft_is_previewed_approved_saved_once_and_exported(
    agent_api, monkeypatch, remote,
):
    client, factory = agent_api
    session_id, run_id, claim, generation = await create_turn(client, factory)
    analysis_id, _ = await _saved_analysis(factory, claim.user_id)
    from app.services import reports

    def unexpected_provider(_role):
        raise AssertionError("A domain tool must not open an additional model call")

    monkeypatch.setattr(reports, "get_llm_provider", unexpected_provider)
    model_calls = []
    if remote:
        settings = get_settings().model_copy(update={
            "agent_model_provider": "openai_compatible", "agent_model_name": "fixture",
        })
        monkeypatch.setattr(agent_internal, "get_settings", lambda: settings)

        async def narrative(_provider, *, messages, operation, max_output_tokens):
            model_calls.append((operation, max_output_tokens))
            assert "Platform role" in messages[1]["content"]
            return {
                "executive_summary": "生成后应当原样保存的职业报告。",
                "interview_pitch": "项目经历须可追溯。",
                "action_suggestions": ["回顾证据"],
                "cited_evidence_ids": [],
            }, {"input_tokens": 75, "output_tokens": 50}

        monkeypatch.setattr(agent_internal._DomainModel, "generate_json_with_usage", narrative)

    def capability_for(attempt, gen):
        return {"X-Agent-Capability": capability.issue(
            user_id=attempt.user_id, session_id=session_id, run_id=run_id,
            attempt=attempt.attempt, runtime_generation=gen, fencing_token=attempt.fencing_token,
        )}

    invoke = "/internal/agent/tools/invoke"
    headers = capability_for(claim, generation)
    saved_jobs = await client.post(
        invoke, headers=headers, json={"name": "list_job_analyses", "args": {}},
    )
    assert saved_jobs.json()["result"]["jobs"][0]["analysis_id"] == analysis_id
    draft = await client.post(invoke, headers=headers, json={
        "name": "generate_career_report", "args": {"analysis_id": analysis_id},
    })
    assert draft.json()["ok"], draft.text
    draft_id = draft.json()["result_ref"]
    page = await client.post(invoke, headers=headers, json={
        "name": "read_tool_result",
        "args": {"result_id": draft_id, "section": "report.verification_items"},
    })
    assert page.json()["result"]["items"]
    args = {"result_id": draft_id}
    write = {"name": "save_career_report", "invocation_id": "save-c1", "args": args}
    denied = await client.post(invoke, headers=headers, json=write)
    assert denied.json()["code"] == "approval_required"
    async with factory.begin() as session:
        assert not list(await session.scalars(select(CareerReport)))
        approval = await store.wait_for_approval(
            session, claim=claim, generation=generation, invocation_id=write["invocation_id"],
            tool=write["name"], args_digest=tools.digest_args(args),
            pending_tool={"tool": write["name"], "invocation_id": write["invocation_id"],
                          "args": args},
        )
    preview = await client.get(
        f"/api/v1/agent/approvals/{approval.id}/preview", params={"user_id": claim.user_id},
    )
    assert preview.status_code == 200 and "Platform role" in preview.json()["content"]
    accepted = await client.post(f"/api/v1/agent/approvals/{run_id}/decision", json={
        "user_id": claim.user_id, "approve": True, "approval_id": approval.id,
    })
    assert accepted.status_code == 200
    async with factory.begin() as session:
        resumed = await store.claim_agent_run(session, owner="scheduler", max_running=2)
        new_generation = await store.bind_generation(session, claim=resumed)
        await store.acknowledge(
            session, claim=resumed, generation=new_generation, slot_id="slot-1",
        )
    accepted_write = {**write, "approval_id": approval.id, "approved": True}
    ids = []
    for _ in range(2):
        response = await client.post(
            invoke, headers=capability_for(resumed, new_generation), json=accepted_write,
        )
        assert response.json()["ok"], response.text
        ids.append(response.json()["result"]["report_id"])
    assert ids[0] == ids[1]
    report = await client.get(f"/api/v1/reports/{ids[0]}/markdown")
    assert report.status_code == 200 and "CareerLens Report v1" in report.text
    if remote:
        assert "生成后应当原样保存的职业报告。" not in preview.json()["content"]
        assert "回顾证据" in preview.json()["content"]
        assert "生成后应当原样保存的职业报告。" not in report.text
        assert "回顾证据" in report.text
        assert len(model_calls) == 1 and model_calls[0][0] == "career_report"


@pytest.mark.parametrize("fact_confirmation", [None, False, True])
async def test_job_draft_and_plan_survive_approval_and_retry(agent_api, fact_confirmation):
    client, factory = agent_api
    session_id, run_id, claim, generation = await create_turn(client, factory)
    await _saved_analysis(factory, claim.user_id)
    invoke = "/internal/agent/tools/invoke"
    headers = _headers(claim, generation)
    proposed = {"confirmed_gaps": ["PostgreSQL"]} if fact_confirmation is not None else None
    draft = await client.post(invoke, headers=headers, json={
        "name": "analyze_skill_gap",
        "args": {"title": "Backend analyst", "jd_text": "Required: Python and PostgreSQL",
                 **({"self_assessment": proposed} if proposed else {})},
    })
    assert draft.json()["ok"], draft.text
    args = {"result_id": draft.json()["result_ref"]}
    write = {"name": "save_job_analysis", "args": args, "invocation_id": "save-job"}
    unapproved = await client.post(invoke, headers=headers, json=write)
    assert unapproved.json()["code"] == "approval_required"
    async with factory.begin() as db:
        approval = await store.wait_for_approval(
            db, claim=claim, generation=generation, invocation_id="save-job",
            tool=write["name"], args_digest=tools.digest_args(args),
            pending_tool={"tool": write["name"], "invocation_id": "save-job", "args": args},
        )
    preview = await client.get(f"/api/v1/agent/approvals/{approval.id}/preview",
                               params={"user_id": claim.user_id})
    assert preview.json()["target"] == "Backend analyst"
    assert preview.json()["requires_self_assessment_confirmation"] is (proposed is not None)
    assert "Required: Python and PostgreSQL" in preview.json()["content"]
    accepted = await client.post(f"/api/v1/agent/approvals/{run_id}/decision", json={
        "user_id": claim.user_id, "approve": True, "approval_id": approval.id,
        "confirm_self_assessment": fact_confirmation is True,
    })
    assert accepted.status_code == 200, accepted.text
    async with factory.begin() as db:
        resumed = await store.claim_agent_run(db, owner="scheduler", max_running=2)
        next_generation = await store.bind_generation(db, claim=resumed)
        await store.acknowledge(db, claim=resumed, generation=next_generation, slot_id="job-slot")
    headers = _headers(resumed, next_generation)
    write.update({"approval_id": approval.id, "approved": True})
    first = await client.post(invoke, headers=headers, json=write)
    if fact_confirmation is False:
        assert not first.json()["ok"]
        assert "Confirm the displayed self-assessment" in first.json()["message"]
        return
    second = await client.post(invoke, headers=headers, json=write)
    result = first.json()["result"]
    assert second.json()["result"] == result
    assert result["analysis_id"] == result["plan_id"]
    saved = await client.get(f"/api/v1/jobs/{result['analysis_id']}")
    assert saved.json()["jd_text"] == "Required: Python and PostgreSQL"
    assert saved.json()["report"]["self_assessment"]["confirmed_gaps"] == (
        ["PostgreSQL"] if fact_confirmation else []
    )
    async with factory.begin() as db:
        await store.settle(db, claim=resumed, generation=next_generation, stop_reason="completed",
                           text="Saved the analysis.")
    final = await client.get(f"/api/v1/runs/{run_id}", params={"user_id": claim.user_id})
    assert final.json()["result"]["saved_outputs"] == [{
        "id": result["analysis_id"], "kind": "analysis", "title": "Backend analyst",
    }]
    assert final.json()["session_id"] == session_id


async def test_internal_tool_gateway_rejects_identity_and_returns_results(agent_api):
    client, factory = agent_api
    _, run_id, claim, generation = await create_turn(client, factory)
    token = capability.issue(
        user_id=claim.user_id,
        session_id=claim.session_id,
        run_id=run_id,
        attempt=claim.attempt,
        runtime_generation=generation,
        fencing_token=claim.fencing_token,
    )
    response = await client.post(
        "/internal/agent/tools/invoke",
        json={"name": "search_evidence", "args": {"query": "Docker"}},
        headers={"X-Agent-Capability": token},
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["result"]["items"] == []

    response = await client.post(
        "/internal/agent/tools/invoke",
        json={"name": "search_evidence", "args": {"query": "Docker", "user_id": "victim"}},
        headers={"X-Agent-Capability": token},
    )
    assert response.json() == {
        "ok": False,
        "code": "identity_in_args",
        "message": "user_id must not be supplied by the model",
    }


async def test_approvals_and_runtime_status(agent_api):
    client, factory = agent_api
    _, run_id, claim, generation = await create_turn(client, factory, user="approver")
    async with factory.begin() as session:
        await store.wait_for_approval(
            session,
            claim=claim,
            generation=generation,
            invocation_id="call-9",
            tool="overwrite_profile",
            args_digest="f" * 64,
        )
    response = await client.get("/api/v1/agent/approvals", params={"user_id": "approver"})
    assert [item["invocation_id"] for item in response.json()] == ["call-9"]
    approval_id = response.json()[0]["id"]

    response = await client.post(
        f"/api/v1/agent/approvals/{run_id}/decision",
        json={"user_id": "approver", "approve": False, "approval_id": approval_id},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"

    response = await client.get("/api/v1/runtime/status", params={"user_id": "approver"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["protocol"] == 1
    assert payload["runs"]["cancelled"] == 1
    assert payload["pending_approvals"] == 0
    assert set(payload["heartbeats"]) == {"worker", "scheduler"}
    assert payload["heartbeats"]["worker"]["healthy"] is False


async def test_runtime_capabilities_reports_limits(agent_api):
    client, _ = agent_api
    response = await client.get(
        "/api/v1/runtime/capabilities", params={"user_id": "agent-user"}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["executor_kinds"] == ["workflow", "agent"]
    assert {
        "get_profile", "read_team_mail", "read_workspace_file", "search_evidence",
        "get_evidence", "search_wiki", "analyze_skill_gap", "generate_career_report",
    }.issubset(payload["read_only_tools"])
    assert payload["limits"]["max_running"] >= 1


async def test_reconnect_replays_events_and_messages_after_cursor(agent_api):
    from app.runtime.agent import store as agent_store

    client, factory = agent_api
    session_id, run_id, claim, generation = await create_turn(client, factory)
    async with factory.begin() as session:
        await agent_store.settle(
            session,
            claim=claim,
            generation=generation,
            stop_reason="completed",
            text="replayed answer",
        )
    response = await client.get(
        f"/api/v1/runs/{run_id}/events",
        params={"user_id": "agent-user", "after_seq": 3},
    )
    kinds = [event["event_type"] for event in response.json()]
    assert kinds[-2:] == ["run.settled", "run.committed"]

    response = await client.get(
        f"/api/v1/agent/sessions/{session_id}/messages",
        params={"user_id": "agent-user", "after_seq": 1},
    )
    assert [item["content"] for item in response.json()] == ["replayed answer"]


async def test_approval_dto_capabilities_and_idempotent_decision(agent_api):
    client, factory = agent_api
    _, run_id, claim, generation = await create_turn(client, factory, user="m5-user")
    args = {"title": "职业笔记", "content": "合成资料"}
    digest = tools.digest_args(args)
    async with factory.begin() as session:
        await store.wait_for_approval(
            session,
            claim=claim,
            generation=generation,
            invocation_id="call-10",
            tool="save_career_note",
            args_digest=digest,
            scope="agent.artifact.write",
            pending_tool={
                "tool": "save_career_note", "invocation_id": "call-10",
                "args": args, "args_digest": digest,
            },
        )
    response = await client.get("/api/v1/agent/approvals", params={"user_id": "m5-user"})
    assert response.status_code == 200
    item = response.json()[0]
    assert item["invocation_id"] == "call-10"
    assert item["tool"] == "save_career_note"
    assert item["args_digest"] == digest
    assert item["scope"] == "agent.artifact.write"
    assert "created_at" in item

    response = await client.get(
        "/api/v1/runtime/capabilities", params={"user_id": "m5-user"}
    )
    payload = response.json()
    assert payload["write_tools"] == [
        "activate_career_learning", "save_career_document", "save_career_note",
        "save_career_report", "save_job_analysis", "save_profile_proposal",
        "update_learning_progress", "write_workspace_file",
    ]
    assert payload["tool_ledger"] is True
    assert {
        "get_profile", "read_team_mail", "read_workspace_file", "search_evidence",
    }.issubset(payload["read_only_tools"])
    preview_url = f"/api/v1/agent/approvals/{item['id']}/preview"
    preview = await client.get(preview_url, params={"user_id": "m5-user"})
    assert preview.status_code == 200
    assert preview.json()["content"] == args["content"]
    foreign = await client.get(preview_url, params={"user_id": "other-user"})
    assert foreign.status_code == 404
    missing = await client.post(
        f"/api/v1/agent/approvals/{run_id}/decision",
        json={"user_id": "m5-user", "approve": True},
    )
    assert missing.status_code == 422
    stale = await client.post(
        f"/api/v1/agent/approvals/{run_id}/decision",
        json={"user_id": "m5-user", "approve": True, "approval_id": "other-approval"},
    )
    assert stale.status_code == 409

    for _ in range(2):
        decision = await client.post(
            f"/api/v1/agent/approvals/{run_id}/decision",
            json={"user_id": "m5-user", "approve": True, "approval_id": item["id"]},
        )
        assert decision.status_code == 200
        assert decision.json()["status"] == "queued"
    conflict = await client.post(
        f"/api/v1/agent/approvals/{run_id}/decision",
        json={"user_id": "m5-user", "approve": False, "approval_id": item["id"]},
    )
    assert conflict.status_code == 409
