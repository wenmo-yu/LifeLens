"""End-to-end state transitions for the third desktop audit."""

import asyncio
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema
from test_agent_audit_regressions import _check_stale_authority, _claim, _queue

from app.core.config import get_settings
from app.core.database import Base
from app.models.run import AgentRun
from app.runtime import heartbeat
from app.runtime import store as workflow
from app.runtime.agent import cli, context, multi, pipe_gateway, store
from app.runtime.agent.scheduler import AgentScheduler, SchedulerConfig


@pytest.mark.parametrize("cancel", [False, True])
async def test_scheduler_dispatches_cli_events_during_a_live_relay(
    session_factory, monkeypatch, cancel,
):
    await _queue(session_factory)
    claim, generation = await _claim(session_factory)
    frames: asyncio.Queue = asyncio.Queue(maxsize=2)
    started, released, closed, observed = (asyncio.Event() for _ in range(4))
    real_append = store.append_event
    count = 0

    async def relay(*args, **kwargs):
        started.set()
        try:
            await released.wait()
        finally:
            closed.set()

    async def append(*args, **kwargs):
        nonlocal count
        event = await real_append(*args, **kwargs)
        count += 1
        if count == 48:
            observed.set()
        return event

    async def next_event(_timeout):
        return await frames.get()

    monkeypatch.setattr(pipe_gateway, "relay", relay)
    monkeypatch.setattr(store, "append_event", append)
    scheduler = AgentScheduler(session_factory, config=SchedulerConfig(turn_timeout=15))
    cli = SimpleNamespace(next_event=next_event, send=None)
    run = asyncio.create_task(scheduler._consume(cli, claim, generation, bridge_token="ticket"))
    try:
        async with asyncio.timeout(10):
            await frames.put({"type": "request", "method": "gateway.request", "id": "c-1"})
            await started.wait()
            for _ in range(48):
                await frames.put({
                    "type": "event", "kind": "message.delta", "payload": {"text": "a" * 4096},
                })
            await observed.wait()
            assert not closed.is_set()
            if cancel:
                run.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await run
            else:
                released.set()
                await frames.put({
                    "type": "event", "kind": "run.settled",
                    "payload": {"stop_reason": "completed", "message": {"text": "done"}},
                })
                assert (await run).outcome == "committed"
            assert closed.is_set()
    finally:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)


async def test_long_session_keeps_early_user_constraints_and_discards_old_epoch(session_factory):
    async with session_factory.begin() as db:
        identity = await store.create_session(db, user_id="audit", title="Long-term")
        session_id = identity.id

    async def add_turn(text, index):
        async with session_factory.begin() as db:
            await store.submit_turn(
                db, user_id="audit", session_id=session_id, text=text, token_id=None,
                request_key=f"long-session:{index}",
            )
        return await _claim(session_factory)

    for index in range(51):
        text = "每周最多练习 3 小时" if index == 0 else f"第 {index} 次例行复盘"
        if index == 1:
            text = "我确认采用 SQL"
        elif index == 20:
            text = "现在每周最多练习 1 小时"
        claim, generation = await add_turn(text, index)
        async with session_factory.begin() as db:
            await store.settle(
                db, claim=claim, generation=generation, stop_reason="completed",
                text="决定：练习 SQL" if index == 0 else "继续复盘。",
            )
    claim, generation = await add_turn("按原来的安排继续", 51)
    scheduler = AgentScheduler(session_factory)
    prompt = context.pack(await scheduler._history(claim))
    assert any("现在每周最多练习 1 小时" in item["content"] for item in prompt)
    assert all("每周最多练习 3 小时" not in item["content"] for item in prompt)
    assert any("用户已确认：我确认采用 SQL" in item["content"] for item in prompt)
    assert all("决定：练习 SQL" not in item["content"] for item in prompt)
    assert prompt[-1]["content"] == "按原来的安排继续"
    async with session_factory.begin() as db:
        await store.settle(
            db, claim=claim, generation=generation, stop_reason="completed", text="ok",
        )
        await workflow.scope(db, "audit", workflow.DELETION, bump=True)
    claim, _ = await add_turn("继续", 52)
    assert await scheduler._history(claim) == [{"role": "user", "content": "继续"}]


async def test_nested_delegation_preserves_scope_and_cascades_cancel(session_factory):
    root_id = await _queue(session_factory)
    root_claim, root_generation = await _claim(session_factory)
    delegation = {"title": "Career review", "experts": [{"role": "researcher", "input": "Review"}]}
    async with session_factory.begin() as db:
        row, _ = await store.require_active_execution(
            db, root_claim, generation=root_generation, lock=True,
        )
        assert await multi.reserve_tool_call(db, row, 2)
        first = await multi.delegate(
            db, run=row, args=delegation, invocation_id="first", args_digest="a" * 64,
            continuation={"turn": 0},
        )
    expert, expert_generation = await _claim(session_factory)
    async with session_factory.begin() as db:
        row, _ = await store.require_active_execution(
            db, expert, generation=expert_generation, lock=True,
        )
        assert await multi.reserve_tool_call(db, row, 2)
        second = await multi.delegate(
            db, run=row, args=delegation, invocation_id="second", args_digest="b" * 64,
            continuation={"turn": 0},
        )
        root_tasks = await multi.list_team_tasks(db, user_id="audit", team_id=first["team_id"])
        nested = next(item for item in root_tasks if item.team_id == second["team_id"]
                      and item.parent_id is None)
        member = next(item for item in root_tasks if item.id == nested.owner_task_id)
        assert member.run_id == expert.run_id
        leaf = next(item for item in root_tasks if item.parent_id == nested.id)
        assert leaf.budget["delegation_depth"] == 2
        assert "delegate_experts" not in leaf.budget["tool_scopes"]
        assert leaf.budget["max_output_tokens"] < member.budget["max_output_tokens"]
    leaf_claim, leaf_generation = await _claim(session_factory)
    async with session_factory.begin() as db:
        row, _ = await store.require_active_execution(
            db, leaf_claim, generation=leaf_generation, lock=True,
        )
        assert not await multi.reserve_tool_call(db, row, 2)
    async with session_factory.begin() as db:
        await multi.record_execution_time(db, claim=leaf_claim, elapsed_ms=700)
        await multi.record_execution_time(db, claim=expert, elapsed_ms=200)
        await db.flush()
        root = await db.get(AgentRun, root_id)
        await db.refresh(root, ["payload"])
        assert root.payload["tree_execution_ms"] == 900
        await workflow.cancel(db, user_id="audit", run_id=root_id)
        assert (await db.get(AgentRun, leaf.run_id)).status == "cancelled"
        assert (await db.get(AgentRun, expert.run_id)).status == "cancelled"


def test_structured_compaction_keeps_required_gap_and_total():
    results = {"analysis_id": "jd", "score": 70, "matches": [
        {"name": "skill", "explanation": "x" * 1000} for _ in range(20)
    ], "gaps": [
        *({"name": f"optional-{index}", "priority": "preferred"} for index in range(10)),
        {"name": "SQL", "priority": "required"},
    ]}
    view = context.compact_result(results, tool="get_job_analysis")
    assert view["gaps"][0]["name"] == "SQL"
    assert view["gaps_total"] == 11 and view["analysis_id"] == "jd"


async def test_expert_batch_reports_available_children_without_partial_creation(
    session_factory, monkeypatch,
):
    settings = get_settings().model_copy(update={"agent_pending_per_user": 2})
    monkeypatch.setattr(store, "get_settings", lambda: settings)
    await _queue(session_factory)
    inputs = [{"role": "researcher", "input": "Read"}, {"role": "reviewer", "input": "Check"}]
    async with session_factory.begin() as db:
        request = {
            "user_id": "audit", "workspace_id": "default", "title": "Review",
            "token_id": None,
        }
        with pytest.raises(multi.ExpertCapacity) as exc:
            await multi.create_team(db, **request, inputs=inputs)
        assert exc.value.available == 1
        assert await store.available_agent_slots(db, "audit") == 1
        _, children = await multi.create_team(db, **request, inputs=inputs[:1])
        assert len(children) == 1
        assert await store.available_agent_slots(db, "audit") == 0


@pytest.mark.parametrize("code", ["scope_insufficient", "claim_lost", "needs_review"])
async def test_authority_errors_and_unknown_effects_end_the_loop(monkeypatch, code):
    frames = []
    monkeypatch.setattr(cli, "emit", lambda kind, payload, **_: frames.append((kind, payload)))

    async def model(_messages, _definitions):
        yield {"type": "tool_call", "id": "tool", "name": "get_profile", "args": {}}
        yield {"type": "done", "stop_reason": "tool_calls"}

    async def tool(*_args, **_kwargs):
        return {"ok": False, "code": code}

    await cli.run_turn(
        {"run_id": "synthetic"}, [{"role": "user", "content": "lookup"}],
        SimpleNamespace(stream_model=model, tool=tool),
    )
    assert frames[-1][1]["stop_reason"] == "failed"
    assert frames[-1][1]["error"] == code


async def test_fresh_process_heartbeat_does_not_mask_stale_dispatch(
    session_factory, monkeypatch,
):
    monkeypatch.setattr(heartbeat, "now_seconds", lambda: 100)
    async with session_factory.begin() as db:
        await heartbeat.beat(db, "scheduler", "a", dispatch_ok=True)
    monkeypatch.setattr(heartbeat, "now_seconds", lambda: 130)
    async with session_factory.begin() as db:
        await heartbeat.beat(db, "scheduler", "a")
        status = (await heartbeat.read_status(db, stale_after_seconds=15))["scheduler"]
        assert status["process_alive"] and not status["healthy"]
        assert status["state"] == "degraded"
    async with session_factory.begin() as db:
        await heartbeat.beat(db, "scheduler", "b")
        status = (await heartbeat.read_status(db, stale_after_seconds=15))["scheduler"]
        assert status["last_scheduler_tick"] is None
        await heartbeat.beat(db, "scheduler", "b", dispatch_ok=True)
        await db.flush()
        assert (await heartbeat.read_status(db, stale_after_seconds=15))["scheduler"]["healthy"]


@pytest.mark.parametrize("change", [True, False, "cancel"], ids=["revoke", "delete", "cancel"])
async def test_postgres_serializes_authority_changes_and_final_commit(change):
    url = os.environ.get("CAREERLENS_AGENT_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set CAREERLENS_AGENT_TEST_POSTGRES_URL for PostgreSQL race tests")
    schema = f"agent_audit_{uuid4().hex}"
    admin = create_async_engine(url)
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    try:
        async with admin.begin() as connection:
            await connection.execute(CreateSchema(schema))
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        await _check_stale_authority(async_sessionmaker(engine, expire_on_commit=False), change)
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        await admin.dispose()
