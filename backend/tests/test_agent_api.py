import asyncio

import httpx
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.routes import agent as agent_routes
from app.core.config import get_settings
from app.core.database import Base, get_session
from app.main import app
from app.models.career_report import CareerReport
from app.models.evidence import Evidence
from app.models.heartbeat import RuntimeHeartbeat
from app.models.profile import ProfileItem
from app.models.run import AgentRun
from app.runtime import heartbeat
from app.runtime.agent import capability, cli, model, multi, store, tools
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


async def test_report_draft_is_previewed_approved_saved_once_and_exported(agent_api, monkeypatch):
    client, factory = agent_api
    session_id, run_id, claim, generation = await create_turn(client, factory)
    analysis_id, _ = await _saved_analysis(factory, claim.user_id)
    from app.services import reports

    def unexpected_provider(_role):
        raise AssertionError("A domain tool must not open an additional model call")

    monkeypatch.setattr(reports, "get_llm_provider", unexpected_provider)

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
        "name": "read_tool_result", "args": {"result_id": draft_id, "section": "report.skill_gaps"},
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
        "save_career_note", "save_career_report", "write_workspace_file",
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
