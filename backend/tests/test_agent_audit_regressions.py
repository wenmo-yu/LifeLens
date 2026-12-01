"""State transitions and domain integration added after the second audit."""

import asyncio

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.database import Base
from app.models.agent import AgentApproval, AgentMessage
from app.models.evidence import Evidence
from app.models.multi import AgentTask
from app.models.profile import ProfileItem
from app.models.run import AgentRun
from app.models.schedule import AgentSchedule
from app.runtime import store as workflow
from app.runtime.agent import (
    context,
    continuation,
    multi,
    pipe_gateway,
    roles,
    schedule,
    store,
    tools,
)
from app.security.auth import create_access_token
from app.services.jobs import analyze_job


async def _queue(factory, user="audit", token_id=None):
    async with factory.begin() as db:
        session = await store.create_session(db, user_id=user, title="audit")
        run, _ = await store.submit_turn(
            db, user_id=user, session_id=session.id, text="current", token_id=token_id,
            request_key=f"audit:{session.id}",
        )
        return run.id


async def _claim(factory):
    async with factory.begin() as db:
        claim = await store.claim_agent_run(db, owner="audit", max_running=1)
        assert claim is not None
        generation = await store.bind_generation(db, claim=claim)
        await store.acknowledge(db, claim=claim, generation=generation, slot_id="audit")
        return claim, generation


async def _park(factory, claim, generation, invocation):
    async with factory.begin() as db:
        approval = await store.wait_for_approval(
            db, claim=claim, generation=generation, invocation_id=invocation,
            tool="save_career_note", args_digest="a" * 64,
            pending_turn={"tool_calls": [], "turn": 0},
            pending_tool={"tool": "save_career_note", "invocation_id": invocation},
        )
        return approval.id


async def _approve(factory, run_id, approval_id):
    async with factory.begin() as db:
        await store.decide_approval(
            db, user_id="audit", run_id=run_id, approval_id=approval_id, approve=True,
        )


async def test_due_quota_and_revocation_do_not_block_normal_claims(session_factory, monkeypatch):
    settings = get_settings().model_copy(update={"agent_pending_per_user": 1})
    monkeypatch.setattr(store, "get_settings", lambda: settings)
    normal = await _queue(session_factory)
    async with session_factory() as db:
        revoked, _ = await create_access_token(db, user_id="revoked", name="r", scopes=["write"])
        revoked.active = False
        await db.commit()
    async with session_factory.begin() as db:
        due = []
        for user, token in (("audit", None), ("revoked", revoked.id), ("other", None)):
            row = await schedule.create_schedule(
                db, user_id=user, workspace_id="default", name=user, prompt="Review",
                interval_seconds=60, start_at=100, actor_token_id=token,
            )
            due.append(row.id)
    async with session_factory.begin() as db:
        dispatched = await schedule.trigger_due(db, now=100)
        assert [row.user_id for row in dispatched] == ["other"]
        queued = await db.get(AgentSchedule, due[0])
        assert (queued.next_due, queued.retry_after) == (100, 130)
        paused = await db.get(AgentSchedule, due[1])
        assert paused.state == "paused"
        history = await schedule.list_occurrences(db, user_id="revoked", schedule_id=due[1])
        assert [(item.status, item.reason) for item in history] == [("failed", "actor_revoked")]
    claim, generation = await _claim(session_factory)
    assert claim.run_id == normal
    async with session_factory.begin() as db:
        assert await schedule.trigger_due(db, now=129) == []
        await store.settle(
            db, claim=claim, generation=generation, stop_reason="completed", text="ok",
        )
    async with session_factory.begin() as db:
        retry = await schedule.trigger_due(db, now=700)
        assert [(row.user_id, row.due_at, row.status) for row in retry] == [
            ("audit", 100, "claimed"), ("other", 160, "skipped"),
        ]


@pytest.mark.parametrize("first_approval", [True, False])
async def test_approval_and_sequential_experts_share_one_continuation(
    session_factory, first_approval,
):
    run_id = await _queue(session_factory)
    claim, generation = await _claim(session_factory)
    previous_id = None
    if first_approval:
        previous_id = await _park(session_factory, claim, generation, "first-write")
        await _approve(session_factory, run_id, previous_id)
        claim, generation = await _claim(session_factory)
        assert continuation.read(claim.payload)["kind"] == "waiting_approval"
    for index in range(2):
        async with session_factory.begin() as db:
            run, _ = await store.require_active_execution(
                db, claim, generation=generation, lock=True,
            )
            result = await multi.delegate(
                db, run=run, args={
                    "title": "Review", "experts": [{"role": "reviewer", "input": "Read evidence"}],
                }, invocation_id=f"expert-{index}", args_digest="b" * 64,
                continuation={"turn": index, "tool_calls": []},
            )
            assert result["waiting"]
            assert continuation.read(run.payload)["kind"] == "waiting_experts"
            teams = await multi.linked_teams(db, run_id)
            team = next(team for team in teams if team.team_id == result["team_id"])
            child = await db.scalar(select(AgentTask).where(AgentTask.parent_id == team.id))
            child_id = child.id
        async with session_factory.begin() as db:
            await multi.cancel_task_tree(db, user_id="audit", task_id=child_id)
            assert (await db.get(AgentTask, team.id)).status == "cancelled"
        claim, generation = await _claim(session_factory)
        assert claim.run_id == run_id
        assert continuation.read(claim.payload)["invocation_id"] == f"expert-{index}"
    current_id = await _park(session_factory, claim, generation, "last-write")
    if previous_id:
        with pytest.raises(store.AgentConflict):
            await _approve(session_factory, run_id, previous_id)
    await _approve(session_factory, run_id, current_id)
    claim, generation = await _claim(session_factory)
    assert continuation.read(claim.payload)["tool"]["approval_id"] == current_id
    async with session_factory.begin() as db:
        assert len(await multi.linked_teams(db, run_id)) == 2
        await store.settle(
            db, claim=claim, generation=generation, stop_reason="completed", text="ok",
        )


async def test_cancel_expires_approval_and_generic_decision_is_rejected(session_factory):
    run_id = await _queue(session_factory)
    claim, generation = await _claim(session_factory)
    approval_id = await _park(session_factory, claim, generation, "pending")
    async with session_factory.begin() as db:
        with pytest.raises(ValueError, match="Agent approval endpoint"):
            await workflow.decide(db, user_id="audit", run_id=run_id, approve=True)
        await workflow.cancel(db, user_id="audit", run_id=run_id)
        assert await store.pending_approvals(db, user_id="audit") == []
        assert (await db.get(AgentApproval, approval_id)).status == "expired"


@pytest.mark.parametrize("revoked", [True, False])
async def test_stale_authority_leaves_no_final_message(tmp_path, revoked):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'authority.sqlite').as_posix()}",
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        await _check_stale_authority(async_sessionmaker(engine, expire_on_commit=False), revoked)
    finally:
        await engine.dispose()


async def _check_stale_authority(session_factory, revoked):
    async with session_factory() as db:
        token, _ = await create_access_token(db, user_id="audit", name="t", scopes=["write"])
    run_id = await _queue(session_factory, token_id=token.id)
    claim, generation = await _claim(session_factory)

    entered = asyncio.Event()

    async def finish():
        async with session_factory.begin() as db:
            entered.set()
            await store.settle(
                db, claim=claim, generation=generation, stop_reason="completed", text="stale",
            )

    async with session_factory.begin() as db:
        await workflow.scope(db, "audit")
        if revoked == "cancel":
            await workflow.cancel(db, user_id="audit", run_id=run_id)
        elif revoked:
            (await db.get(type(token), token.id)).active = False
        else:
            await workflow.scope(db, "audit", workflow.DELETION, bump=True)
        settlement = asyncio.create_task(finish())
        await entered.wait()
        await asyncio.sleep(0.02)
        assert not settlement.done()
    expected = store.StaleClaim if revoked == "cancel" else (
        workflow.RunAccessRevoked if revoked else workflow.StaleInput
    )
    with pytest.raises(expected):
        await asyncio.wait_for(settlement, timeout=5)
    async with session_factory() as db:
        assert await db.scalar(select(AgentMessage).where(
            AgentMessage.run_id == run_id, AgentMessage.role == "assistant",
        )) is None


async def test_cancelling_finished_expert_preserves_committed_result(session_factory):
    async with session_factory.begin() as db:
        parent, children = await multi.create_team(
            db, user_id="audit", workspace_id="default", title="Review",
            inputs=[{"role": "researcher", "input": "Review evidence"}], token_id=None,
        )
    claim, generation = await _claim(session_factory)
    assert claim.run_id == children[0].run_id
    async with session_factory.begin() as db:
        await store.settle(
            db, claim=claim, generation=generation, stop_reason="completed", text="finished",
        )
        child = await multi.cancel_task_tree(db, user_id="audit", task_id=children[0].id)
        assert child.status == "succeeded" and child.result["text"] == "finished"
        assert (await db.get(AgentRun, claim.run_id)).status == "succeeded"
        assert (await db.get(AgentTask, parent.id)).status == "succeeded"


async def test_retry_intersects_original_expert_budget_and_current_scopes(session_factory):
    async with session_factory.begin() as db:
        _, children = await multi.create_team(
            db, user_id="audit", workspace_id="default", title="Review",
            inputs=[{"role": "researcher", "input": "Review evidence"}], token_id=None,
            parent_tools={"search_evidence", "send_team_update"},
            budget={"max_turns": 2, "max_input_bytes": 8000, "max_output_tokens": 1200},
        )
        original = children[0]
    async with session_factory() as db:
        token, _ = await create_access_token(db, user_id="audit", name="w", scopes=["write"])
    async with session_factory.begin() as db:
        _, retried = await multi.retry_task(
            db, user_id="audit", task_id=original.id, token_id=token.id,
        )
        assert retried[0].budget == {**original.budget, "tool_scopes": ["send_team_update"]}


def test_context_compaction_persists_excerpts_and_leaves_complete_pairs():
    history = []
    for index in range(12):
        history.extend([
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": f"call-{index}", "name": "get_evidence"},
            ]},
            {"role": "tool", "tool_call_id": f"call-{index}", "content": "证据 " * 140},
        ])
    recent, summary = context.compact_turn(history, [], 6000)
    packed = context.pack(
        [{"role": "user", "content": "current"}, *recent], 6000,
        summary=summary, citations=[{"evidence_id": "ev-1"}],
    )
    assert summary and "ev-1" in packed[0]["content"]
    assert packed[1]["content"] == "current"
    assert packed[-1]["tool_call_id"] == "call-11"
    assert all(a["tool_calls"][0]["id"] == b["tool_call_id"]
               for a, b in zip(packed[2::2], packed[3::2], strict=True))
    older = {"pending_tool": {"approval_id": "a"}, "pending_delegation": {"invocation_id": "b"}}
    assert continuation.read(older)["kind"] == "waiting_approval"


async def test_role_session_freezes_settings_and_rejects_invalid_output(session_factory):
    async with session_factory.begin() as db:
        role = await roles.create_role(
            db, user_id="audit", workspace_id="default", name="role", template="career_coach",
            prompt="Respond with JSON.", tool_allowlist=["get_evidence"],
            actor_token_id=None, budget={"max_turns": 2}, model_policy={"provider": "demo"},
            output_schema={"type": "object", "required": ["answer"]},
        )
        run, _ = await store.submit_turn(
            db, user_id="audit", session_id=role.session_id,
            text="answer", token_id=None, request_key="role-direct-1",
        )
        assert run.payload["agent_limits"]["max_turns"] == 2
        assert run.payload["role"]["model_policy"] == {"provider": "demo"}
        await roles.update_role(db, user_id="audit", role_id=role.id, budget={"max_turns": 5})
    claim, generation = await _claim(session_factory)
    assert claim.payload["role"]["role_version"] == 1
    async with session_factory.begin() as db:
        settled = await store.settle(
            db, claim=claim, generation=generation, stop_reason="completed", text="{}",
        )
        assert settled.status == "failed"
        assert settled.error_code == "invalid_role_output"


async def test_career_tools_use_domain_results_and_account_scope(session_factory):
    run_id = await _queue(session_factory)
    async with session_factory.begin() as db:
        item = Evidence(
            user_id="audit", source_type="text", source_name="project",
            content="I used Python in a project.",
        )
        db.add(item)
        await db.flush()
        evidence_id = item.id
        db.add(ProfileItem(
            user_id="audit", category="skill", name="Python", confidence=1, level=2,
            evidence_ids=[evidence_id],
        ))
    jd = {"title": "Developer", "jd_text": "Required: Python and Docker."}
    async with session_factory() as db:
        analysis = await analyze_job(db, user_id="audit", weekly_hours=6, **jd)
        analysis_id = analysis.id
    async with session_factory.begin() as db:
        async def invoke(name, args, user="audit"):
            return await tools.invoke(db, user_id=user, run_id=run_id, name=name, args=args)

        assert (await invoke("get_evidence", {"evidence_id": evidence_id}))["items"][0][
            "source_name"
        ] == "project"
        with pytest.raises(tools.ToolRejected, match="Evidence not found"):
            await invoke("get_evidence", {"evidence_id": evidence_id}, user="foreign")
        assert (await invoke("get_job_requirements", {"jd_text": jd["jd_text"]}))["requirements"]
        assert (await invoke("analyze_skill_gap", jd))["verify"][0]["name"] == "Docker"
        assert (await invoke("propose_learning_plan", jd))["learning_path"]
        lookup = {"analysis_id": analysis_id}
        assert (await invoke("get_job_analysis", lookup))["analysis_id"] == analysis_id
        assert (await invoke("get_learning_plan", lookup))["learning_path"]
        assert (await invoke("generate_career_report", lookup))["report"]["verification_items"]
        assert (await invoke("propose_profile_update", {"message": "想做 Python"}))["changes"]
        assert (await invoke("search_wiki", {"query": "Docker"}))["pages"] == []
        assert (await invoke("get_learning_progress", {"plan_id": analysis_id}))["items"] == []
        assert (await db.get(AgentRun, run_id)).status == "queued"


async def test_stdio_gateway_relays_fixed_api_paths_and_streams(monkeypatch):
    tasks = set()
    real_client = httpx.AsyncClient

    async def handle(request):
        assert request.url.host == "trusted-api"
        assert request.headers["X-Agent-Capability"] == "owned-by-scheduler"
        assert b"owned-by-scheduler" not in request.content
        return httpx.Response(200, text='data: {"type":"done"}\n\ndata: [DONE]\n\n')

    monkeypatch.setattr(pipe_gateway.httpx, "AsyncClient", lambda **kwargs: real_client(
        **kwargs, transport=httpx.MockTransport(handle),
    ))

    def send(frame):
        task = asyncio.create_task(pipe_gateway.relay(
            frame, send=pipe.receive, api_base="http://trusted-api",
            token="owned-by-scheduler", timeout=1,
        ))
        tasks.add(task)

    pipe = pipe_gateway.Transport(send)
    async with real_client(base_url="http://pipe.invalid", transport=pipe) as client:
        response = await client.post("/internal/agent/model/complete", json={"messages": []})
        assert response.text == 'data: {"type":"done"}\n\ndata: [DONE]\n\n'
        with pytest.raises(httpx.RequestError):
            await client.post("/api/v1/access", json={})
    await asyncio.gather(*tasks)
    assert pipe.replies == {}
