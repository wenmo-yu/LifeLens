"""Agent scheduler: admission, warm pool, bind, drive and settlement (M3/M4).

One scheduler process owns agent runs. It never generates answers; it spawns a
per-session CLI, relays JSONL frames, and commits facts after validating the
attempt, runtime generation and fencing token.

Settlement path: ``run.acknowledged`` (CLI accepted) -> ``run.settled`` (CLI
finished) -> ``run.committed`` + terminal status (database authority).
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import math
import signal
import sys
import time
import uuid
from collections import deque
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.models.agent import AgentApproval, AgentRuntimeSlot, AgentSession
from app.models.heartbeat import RuntimeHeartbeat
from app.models.multi import TERMINAL_TASK_STATES, AgentTask
from app.models.run import AgentRun
from app.runtime import heartbeat as process_heartbeat
from app.runtime import logs, sandbox
from app.runtime.agent import capability, continuation, execution, multi, pipe_gateway, store, tools
from app.runtime.agent import context as agent_context
from app.runtime.agent import schedule as schedule_service
from app.runtime.agent import wake as wake_service
from app.runtime.agent.pool import Pool
from app.runtime.store import (
    DELETION,
    RunAccessRevoked,
    StaleInput,
    dialect_insert,
    now_seconds,
    read_scope,
    scope,
)
from app.services import personal_reflection, personal_review_model

LOG = logging.getLogger(__name__)
PROTOCOL = 1
# Runtime JSONL v1 uses independent increasing numeric sequences per direction.
_SCHEDULER_REQUEST_SEQ = itertools.count(1)
ALLOWED_EVENTS = {
    "message.delta",
    "message.completed",
    "tool.requested",
    "tool.completed",
    "approval.requested",
    "run.settled",
}


@dataclass
class SchedulerConfig:
    max_running: int = 2
    warm_target: int = 1
    warm_max: int = 2
    total_cap: int = 6
    warm_ttl: float = 600.0
    idle_bound_ttl: float = 300.0
    turn_timeout: float = 180.0
    bind_timeout: float = 30.0
    poll_seconds: float = 0.25
    history_limit: int = 20
    reuse_session_runtime: bool = False

    @classmethod
    def from_settings(cls) -> SchedulerConfig:
        settings = get_settings()
        return cls(
            max_running=settings.agent_max_running,
            warm_target=settings.agent_warm_target,
            warm_max=settings.agent_warm_max,
            total_cap=settings.agent_total_cap,
            warm_ttl=settings.agent_warm_ttl_seconds,
            idle_bound_ttl=settings.agent_idle_bound_seconds,
            turn_timeout=settings.agent_turn_timeout_seconds,
            bind_timeout=30.0,
            poll_seconds=settings.agent_scheduler_poll_seconds,
            reuse_session_runtime=settings.agent_reuse_session_runtime,
        )


class CliProcess:
    """One warm/bound CLI process with JSONL request/response handling."""

    def __init__(self, slot_id: str, process: asyncio.subprocess.Process, *, brokered=False):
        self.slot_id = slot_id
        self.process = process
        self.brokered = brokered
        self.pending: deque[dict] = deque()
        self.stderr_tail: deque[str] = deque(maxlen=20)
        self._stderr_task = asyncio.create_task(self._drain_stderr())
        self._send_lock = asyncio.Lock()

    async def _drain_stderr(self) -> None:
        assert self.process.stderr is not None
        while True:
            line = await self.process.stderr.readline()
            if not line:
                return
            self.stderr_tail.append(line.decode("utf-8", "replace").rstrip()[:500])

    async def send(self, frame: dict) -> None:
        assert self.process.stdin is not None
        async with self._send_lock:
            self.process.stdin.write((json.dumps(frame, ensure_ascii=False) + "\n").encode())
            await self.process.stdin.drain()

    async def read_frame(self, timeout: float) -> dict:
        assert self.process.stdout is not None
        line = await asyncio.wait_for(self.process.stdout.readline(), timeout=timeout)
        if not line:
            raise EOFError("CLI closed stdout")
        return json.loads(line.decode("utf-8", "strict"))

    async def request(self, method: str, params: dict, timeout: float) -> dict:
        request_id = f"s-{next(_SCHEDULER_REQUEST_SEQ)}"
        await self.send(
            {"v": 1, "type": "request", "id": request_id, "method": method, "params": params}
        )
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{method} timed out")
            frame = await self.read_frame(remaining)
            if frame.get("type") == "event":
                self.pending.append(frame)
                continue
            if frame.get("type") == "response" and frame.get("id") == request_id:
                if not frame.get("ok"):
                    error = frame.get("error") or {}
                    raise RuntimeError(error.get("code", "cli_error"))
                return frame.get("result") or {}

    async def next_event(self, timeout: float) -> dict:
        if self.pending:
            return self.pending.popleft()
        return await self.read_frame(timeout)

    async def stop(self) -> None:
        try:
            if self.process.stdin is not None:
                self.process.stdin.close()
            if self.process.returncode is None:
                self.process.terminate()
                try:
                    await asyncio.wait_for(self.process.wait(), timeout=3)
                except TimeoutError:
                    self.process.kill()
                    await self.process.wait()
        finally:
            self._stderr_task.cancel()
            await asyncio.gather(self._stderr_task, return_exceptions=True)


@dataclass
class DriveResult:
    outcome: str
    stop_reason: str | None = None
    error: str | None = None


class AgentScheduler:
    def __init__(
        self,
        factory: async_sessionmaker,
        *,
        owner: str | None = None,
        config: SchedulerConfig | None = None,
        cli_command: list[str] | None = None,
        api_base: str | None = None,
    ):
        self.factory = factory
        self.owner = owner or str(uuid.uuid4())
        self.config = config or SchedulerConfig.from_settings()
        self.cli_command = cli_command or [
            sys.executable,
            "-m",
            get_settings().agent_cli_module,
            "--warm",
        ]
        self.api_base = api_base or get_settings().agent_api_base
        self.pool = Pool(
            warm_target=self.config.warm_target,
            warm_max=self.config.warm_max,
            total_cap=self.config.total_cap,
            warm_ttl=self.config.warm_ttl,
            idle_bound_ttl=self.config.idle_bound_ttl,
        )
        self.processes: dict[str, CliProcess] = {}
        self.tasks: set[asyncio.Task] = set()
        self.personal_review_task: asyncio.Task | None = None
        self.intelligence_task: asyncio.Task | None = None
        self.last_review_poll = 0.0
        self.last_intelligence_poll = 0.0
        self.stopping = asyncio.Event()
        self.started_at = time.time()
        self.last_heartbeat = 0.0
        self.last_dispatch = 0.0
        self.last_staged_purge = 0.0

    # ---- lifecycle ---------------------------------------------------
    async def startup(self) -> None:
        """Reconcile slots left by a previous scheduler; they are not trusted."""

        async with self.factory.begin() as session:
            await session.execute(
                update(AgentRuntimeSlot)
                .where(AgentRuntimeSlot.state.not_in(("faulted", "terminated")))
                .values(
                    state="faulted",
                    pid=None,
                    diagnostics={"fault_reason": "scheduler_restart"},
                )
            )
        await self._reconcile_after_gap()
        # E2/F9: check every owner's migration state before new Job/Agent
        # production is allowed. Reconciled owners become ready and their
        # legacy runs are retired; unmigrated/failed owners stay readable but
        # their new-authority writes are fenced until the maintenance upgrade
        # completes. New owners are classified ready without waiting.
        async with self.factory.begin() as session:
            from app.services.intelligence.migration import reconcile_owner_states

            report = await reconcile_owner_states(session)
        if report["retired"]:
            LOG.info("agent scheduler retired migrated legacy runs: %s", report["retired"])
        if report["pending"]:
            LOG.warning(
                "agent scheduler found %s owner(s) pending migration; "
                "new cognition production is fenced until upgrade",
                len(report["pending"]),
            )
        LOG.info("agent scheduler %s started", self.owner)

    async def _reconcile_after_gap(self) -> None:
        """Explain and compensate schedules missed while the scheduler was gone.

        The previous heartbeat is read before this instance writes its own, so
        ``[last_seen, now]`` is the real downtime window. The wake service
        delegates to the ordinary trigger, which keeps the misfire policy and
        ``(schedule_id, due_at)`` idempotency as the single authority. A failure
        here must never prevent the scheduler from starting.
        """

        try:
            async with self.factory.begin() as session:
                previous = await session.get(RuntimeHeartbeat, "scheduler")
                if previous is None:
                    return
                last_seen = int(previous.heartbeat_at)
                now = now_seconds()
                if now <= last_seen:
                    return
                report = await wake_service.reconcile(
                    session, last_seen=last_seen, now=now
                )
            if report.missed_due:
                LOG.info(
                    "wake reconcile gap=%ss missed=%s triggered=%s skipped=%s",
                    report.observed_gap_seconds,
                    report.missed_due,
                    report.triggered,
                    report.skipped,
                )
        except Exception:
            LOG.exception("wake reconciliation failed")

    async def shutdown(self) -> None:
        self.stopping.set()
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.personal_review_task is not None:
            self.personal_review_task.cancel()
            await asyncio.gather(self.personal_review_task, return_exceptions=True)
        if self.intelligence_task is not None:
            self.intelligence_task.cancel()
            await asyncio.gather(self.intelligence_task, return_exceptions=True)
        for process in list(self.processes.values()):
            await process.stop()
        self.processes.clear()

    # ---- main loop ---------------------------------------------------
    async def tick(self) -> None:
        now = time.monotonic()
        if now - self.last_heartbeat >= 5.0:
            async with self.factory.begin() as session:
                await process_heartbeat.beat(session, "scheduler", self.owner)
            self.last_heartbeat = now
        # K12: staged import drafts are independent sources with a 7-day TTL.
        # Enforce it on a maintenance tick as well as every read path so an
        # untouched draft cannot keep chat bodies indefinitely. K03 forbids
        # matching unrelated drafts by body hash; only expired jobs are purged.
        if now - self.last_staged_purge >= 60.0:
            self.last_staged_purge = now
            try:
                from app.services import chat_archive as chats

                async with self.factory.begin() as session:
                    await chats.purge_expired_staged_all(session)
            except SQLAlchemyError:
                LOG.exception("Expired chat staging purge failed")
        # Durable schedules are internal planners: they only enqueue ordinary
        # agent runs, so they stay on the same authority path as user turns.
        try:
            async with self.factory.begin() as session:
                await schedule_service.trigger_due(session)
        except SQLAlchemyError:
            LOG.exception("Schedule polling failed")
        try:
            async with self.factory.begin() as session:
                await personal_reflection.trigger_due_reviews(session)
        except SQLAlchemyError:
            LOG.exception("Personal review schedule polling failed")
        if now - self.last_review_poll >= 5.0 and (
            self.personal_review_task is None or self.personal_review_task.done()
        ):
            self.last_review_poll = now
            self.personal_review_task = asyncio.create_task(self._review_model_once())
        if now - self.last_intelligence_poll >= 5.0 and (
            self.intelligence_task is None or self.intelligence_task.done()
        ):
            self.last_intelligence_poll = now
            self.intelligence_task = asyncio.create_task(self._intelligence_once())
        try:
            async with self.factory.begin() as session:
                await multi.reconcile_finished_children(session)
        except SQLAlchemyError:
            LOG.exception("Team reconciliation failed")
        await self._retire_deleted_sessions()
        for slot in self.pool.evict_idle():
            await self._retire(slot, "evicted")
        await self._refill_warm()
        claim = None
        due = now - self.last_dispatch >= 5.0
        saturated = len(self.tasks) >= self.config.max_running
        if not saturated or due:
            async with self.factory.begin() as session:
                if not saturated:
                    claim = await store.claim_agent_run(
                        session, owner=self.owner, max_running=self.config.max_running,
                    )
                if due:
                    await process_heartbeat.beat(session, "scheduler", self.owner, dispatch_ok=True)
        if due:
            self.last_dispatch = now
        if claim is None:
            return
        task = asyncio.create_task(self._drive(claim))
        self.tasks.add(task)
        task.add_done_callback(self._on_drive_done)

    async def run_forever(self) -> None:
        await self.startup()
        while not self.stopping.is_set():
            try:
                await self.tick()
            except Exception:  # keep the scheduler alive; log with traceback
                LOG.exception("scheduler tick failed")
            try:
                await asyncio.wait_for(
                    self.stopping.wait(), timeout=self.config.poll_seconds
                )
            except TimeoutError:
                pass

    def _on_drive_done(self, task: asyncio.Task) -> None:
        self.tasks.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            LOG.error("agent drive failed", exc_info=error)

    async def _review_model_once(self) -> None:
        try:
            await personal_review_model.process_one(self.factory)
            # M1.4: the legacy chat worker no longer produces new cognition.
            # New runs go to the unified Finding kernel via _intelligence_once.
            # Old in-flight tasks keep their read-only receipts; late results are
            # fenced by the new worker's authorisation checks.
        except SQLAlchemyError:
            LOG.exception("Scheduled personal model job failed")

    async def _intelligence_once(self) -> None:
        """M1 unified cognition worker, on its own tick (spec §5.4)."""
        try:
            from app.services.intelligence import worker as intelligence_worker

            while await intelligence_worker.process_one(self.factory):
                pass
        except SQLAlchemyError:
            LOG.exception("Scheduled intelligence job failed")

    async def _retire_deleted_sessions(self) -> None:
        idle = self.pool.idle_bound()
        if not idle:
            return
        async with self.factory() as db:
            existing = set(await db.scalars(select(AgentSession.id).where(
                AgentSession.id.in_([slot.session_id for slot in idle]),
            )))
        for slot in idle:
            if slot.idle and slot.session_id not in existing:
                await self._retire(slot, "session_deleted")

    async def _refill_warm(self) -> None:
        if self.pool.warm_deficit() <= 0:
            return
        if not self.pool.can_spawn():
            return
        if time.monotonic() < self.pool.next_spawn_at:
            return
        slot = self.pool.spawn(str(uuid.uuid4()))
        try:
            await self._spawn_warm(slot)
        except Exception as exc:
            LOG.warning("warm spawn failed: %s", type(exc).__name__)

    async def _spawn_warm(self, slot) -> None:
        try:
            await self._persist_slot(slot)
            settings = get_settings()
            brokered = settings.agent_sandbox == "appcontainer"
            if brokered:
                process = await self._spawn_in_container(settings)
            else:
                process = await asyncio.create_subprocess_exec(
                    *self.cli_command,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    limit=1 << 20,
                    env=_cli_env(),
                )
            cli = CliProcess(slot.slot_id, process, brokered=brokered)
            slot.diagnostics["sandbox"] = "appcontainer" if brokered else "off"
            self.processes[slot.slot_id] = cli
            frame = await cli.next_event(self.config.bind_timeout)
            if frame.get("kind") != "runtime.ready":
                raise RuntimeError("CLI did not announce readiness")
            self.pool.mark_warm(slot, pid=process.pid)
            await self._persist_slot(slot)
        except (Exception, asyncio.CancelledError) as exc:
            self.pool.fault(slot, f"spawn_failed:{type(exc).__name__}")
            cli = self.processes.pop(slot.slot_id, None)
            try:
                if cli is not None:
                    await cli.stop()
            finally:
                await self._persist_slot(slot)
            raise

    async def _spawn_in_container(self, settings):
        """Start the CLI inside the AppContainer using the staged runtime.

        The staged runtime exists because the container cannot traverse the
        development tree; ``tools/sandbox_stage.py`` copies the interpreter and
        the app under %LOCALAPPDATA% and grants read/execute once.
        """

        runtime = str(getattr(settings, "agent_sandbox_runtime", "") or "").strip()
        if not runtime:
            raise RuntimeError("AGENT_SANDBOX_RUNTIME is required for appcontainer mode")
        root = Path(runtime)
        backend_dir = root / "backend"
        python = root / "python" / "python.exe"
        site = _sandbox_site(root)
        if not python.exists() or not backend_dir.exists() or not site.exists():
            raise RuntimeError(f"staged runtime is incomplete: {root}")
        command = [str(python), "-m", settings.agent_cli_module, "--warm"]
        return await sandbox.popen(command, cwd=backend_dir, env=_sandbox_cli_env(settings))

    async def _acquire_slot(self, claim: store.AgentClaim, generation: int):
        slot = self.pool.reserve(
            session_id=claim.session_id, generation=generation, run_id=claim.run_id
        )
        if slot is None:
            if not self.pool.can_spawn() and self.pool.idle_bound():
                oldest = min(self.pool.idle_bound(), key=lambda item: item.state_changed_at)
                await self._retire(oldest, "capacity")
            if not self.pool.can_spawn():
                return None
            slot = self.pool.spawn(str(uuid.uuid4()))
            await self._spawn_warm(slot)
            slot = self.pool.reserve(
                session_id=claim.session_id, generation=generation, run_id=claim.run_id
            )
        return slot

    # ---- one run -----------------------------------------------------
    async def _drive(self, claim: store.AgentClaim) -> DriveResult:
        started = time.monotonic()
        slot = None
        heartbeat: asyncio.Task | None = None
        consumer: asyncio.Task | None = None
        reuse = False
        try:
            payload = claim.payload or {}
            state = continuation.read(payload)
            pending_tool = {}
            if state.get("kind") == "waiting_approval":
                pending_tool = dict(state.get("tool") or {})
            pending_turn = dict(state.get("round") or {}) if pending_tool else {}
            recovering = bool(pending_tool and pending_turn)
            if state.get("kind") == "waiting_approval" and (
                not recovering or not await self._approval_is_valid(claim, pending_tool)
            ):
                # 批准丢失或 digest 变化：失败且不执行任何写工具。
                await self._fail(claim, "approval_mismatch", retry=False)
                return DriveResult("rejected", error="approval_mismatch")
            async with self.factory.begin() as session:
                generation = await store.bind_generation(session, claim=claim)
            slot = await self._acquire_slot(claim, generation)
            if slot is None:
                await self._fail(claim, "no_capacity", retry=True)
                return DriveResult("rejected", error="no_capacity")
            await self._persist_slot(slot)
            cli = self.processes.get(slot.slot_id)
            if cli is None:
                self.pool.fault(slot, "process_missing")
                await self._persist_slot(slot)
                await self._fail(claim, "process_missing", retry=True)
                return DriveResult("faulted", error="process_missing")

            messages = await self._history(claim)
            token = capability.issue(
                user_id=claim.user_id,
                session_id=claim.session_id,
                run_id=claim.run_id,
                attempt=claim.attempt,
                runtime_generation=generation,
                fencing_token=claim.fencing_token,
                ttl_seconds=max(
                    get_settings().agent_capability_ttl_seconds,
                    math.ceil(self.config.bind_timeout + self.config.turn_timeout) + 1,
                ),
            )
            await cli.request(
                "runtime.bind",
                {
                    "session_id": claim.session_id,
                    "runtime_generation": generation,
                    "run_id": claim.run_id,
                    "attempt": claim.attempt,
                    "api_base": "http://agent-pipe.invalid" if cli.brokered else self.api_base,
                    "capability": "" if cli.brokered else token,
                    "gateway_pipe": cli.brokered,
                    "protocol": PROTOCOL,
                    "messages": messages,
                },
                self.config.bind_timeout,
            )
            self.pool.mark_ready(slot)
            await self._persist_slot(slot)
            start_params = {
                "run_id": claim.run_id,
                "attempt": claim.attempt,
                "runtime_generation": generation,
                "input": claim.text,
                "max_turns": execution.effective_limits(
                    payload.get("agent_limits") or {}, get_settings(),
                )["max_turns"],
            }
            if payload.get("personal_selection"):
                start_params["personal_read_enabled"] = True
            if recovering:
                start_params["pending_tool"] = pending_tool
                start_params["pending_turn"] = pending_turn
            elif state.get("kind") == "model_checkpoint":
                start_params["checkpoint"] = state["checkpoint"]
            elif state.get("kind") == "waiting_experts":
                start_params["pending_delegation"] = state
            await cli.request("run.start", start_params, self.config.bind_timeout)
            async with self.factory.begin() as session:
                await store.acknowledge(
                    session, claim=claim, generation=generation, slot_id=slot.slot_id
                )
            self.pool.mark_running(slot)
            await self._persist_slot(slot)

            heartbeat = asyncio.create_task(self._keep_lease(claim))
            consumer = asyncio.create_task(self._consume(
                cli, claim, generation, bridge_token=token if cli.brokered else None,
            ))
            finished, _ = await asyncio.wait(
                (heartbeat, consumer), return_when=asyncio.FIRST_COMPLETED,
            )
            if consumer in finished:
                result = consumer.result()
            else:
                heartbeat.result()
                consumer.cancel()
                await asyncio.gather(consumer, return_exceptions=True)
                try:
                    await cli.request("run.cancel", {"run_id": claim.run_id}, 1)
                except (TimeoutError, EOFError, OSError, RuntimeError):
                    pass  # The owned process is retired below even without its ACK.
                result = DriveResult("stopped", error="lease_lost")
            await self._sync_task(claim)
            reuse = (
                self.config.reuse_session_runtime and result.outcome == "committed"
                and result.stop_reason == "completed"
            )
            return result
        except (RunAccessRevoked, StaleInput) as exc:
            reason = "permission_revoked" if isinstance(exc, RunAccessRevoked) else "inputs_deleted"
            await self._fail(claim, reason, retry=False)
            return DriveResult("rejected", error=reason)
        except store.StaleClaim:
            if slot is not None:
                self.pool.fault(slot, "stale_generation")
                await self._persist_slot(slot)
            await self._fail(claim, "stale_generation", retry=True)
            return DriveResult("stale", error="stale_generation")
        except asyncio.CancelledError:
            await self._fail(claim, "scheduler_shutdown", retry=True)
            raise
        except (TimeoutError, EOFError, RuntimeError) as exc:
            reason = "cli_timeout" if isinstance(exc, TimeoutError) else (
                "cli_exit" if isinstance(exc, EOFError) else "cli_error"
            )
            if slot is not None:
                self.pool.fault(slot, reason)
                await self._persist_slot(slot)
            await self._fail(claim, reason, retry=True)
            return DriveResult("faulted", error=reason)
        except Exception as exc:  # durable failure must not hang the run
            LOG.exception("agent drive crashed")
            await self._fail(claim, f"internal:{type(exc).__name__}", retry=True)
            return DriveResult("failed", error=type(exc).__name__)
        finally:
            running = [task for task in (heartbeat, consumer) if task is not None]
            for task in running:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)
            try:
                async with self.factory.begin() as session:
                    await multi.record_execution_time(
                        session, claim=claim, elapsed_ms=round((time.monotonic() - started) * 1000),
                    )
            except SQLAlchemyError:
                LOG.exception("Failed to record Agent execution time")
            if slot is not None and not (reuse and await self._reset_slot(slot)):
                await self._retire(slot, "run_finished")

    async def _reset_slot(self, slot) -> bool:
        cli = self.processes.get(slot.slot_id)
        if cli is None or self.stopping.is_set():
            return False
        try:
            response = await cli.request("runtime.reset", {
                "run_id": slot.run_id, "session_id": slot.session_id,
                "runtime_generation": slot.generation,
            }, self.config.bind_timeout)
            if not response.get("reset"):
                return False
            cli.pending.clear()
            self.pool.mark_idle(slot)
            slot.busy = True
            await self._persist_slot(slot)
            slot.busy = False
        except (EOFError, TimeoutError, OSError, RuntimeError, SQLAlchemyError):
            return False
        return True

    async def _frames(self, cli: CliProcess, bridge_token: str | None):
        deadline = time.monotonic() + self.config.turn_timeout
        reader: asyncio.Task | None = None
        relay: asyncio.Task | None = None
        requests: set[str] = set()
        ending: asyncio.Event | None = None
        try:
            while (remaining := deadline - time.monotonic()) > 0:
                if reader is None:
                    reader = asyncio.create_task(cli.next_event(remaining))
                active = {reader} if relay is None else {reader, relay}
                done, _ = await asyncio.wait(
                    active, timeout=remaining, return_when=asyncio.FIRST_COMPLETED,
                )
                if not done:
                    break
                if relay is not None and relay in done:
                    relay.result()
                    relay = None
                    ending = None
                if reader not in done:
                    continue
                frame = reader.result()
                reader = None
                if bridge_token and frame.get("type") == "request":
                    request_id = frame.get("id")
                    if (
                        frame.get("method") != "gateway.request"
                        or not isinstance(request_id, str) or request_id in requests
                        or len(requests) >= 512
                    ):
                        raise RuntimeError("Invalid or duplicate sandbox gateway request")
                    if relay is not None and ending and ending.is_set():
                        await asyncio.wait_for(relay, timeout=remaining)
                        relay = None
                    if relay is not None:
                        raise RuntimeError("Unexpected or overlapping sandbox gateway request")
                    requests.add(request_id)
                    ending = asyncio.Event()

                    async def send(frame, marker=ending):
                        if frame.get("end"):
                            marker.set()
                        await cli.send(frame)

                    relay = asyncio.create_task(pipe_gateway.relay(
                        frame, send=send, api_base=self.api_base,
                        token=bridge_token, timeout=remaining,
                    ))
                else:
                    yield frame
            raise TimeoutError("turn timed out")
        finally:
            pending = [task for task in (reader, relay) if task is not None]
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def _consume(
        self, cli: CliProcess, claim: store.AgentClaim, generation: int,
        *, bridge_token: str | None = None,
    ):
        async with aclosing(self._frames(cli, bridge_token)) as frames:
            return await self._consume_events(frames, claim, generation)

    async def _consume_events(self, frames, claim: store.AgentClaim, generation: int):
        async for frame in frames:
            if frame.get("type") != "event":
                continue
            if frame.get("run_id") not in (None, claim.run_id):
                raise RuntimeError("event for a different run")
            if int(frame.get("attempt", 0) or 0) not in (0, claim.attempt):
                raise store.StaleClaim("event from a stale attempt")
            if int(frame.get("runtime_generation", 0) or 0) not in (0, generation):
                raise store.StaleClaim("event from a stale runtime generation")
            kind = str(frame.get("kind", ""))
            payload = frame.get("payload") or {}
            if kind == "run.parked":
                if await self._expert_wait_committed(claim):
                    return DriveResult("waiting_experts")
                raise store.StaleClaim("Expert wait is not current")
            if kind == "run.settled":
                message = payload.get("message") or {}
                async with self.factory.begin() as session:
                    settled = await store.settle(
                        session,
                        claim=claim,
                        generation=generation,
                        stop_reason=str(payload.get("stop_reason", "completed")),
                        text=str(message.get("text", "")),
                        citations=list(message.get("citations") or []),
                        usage=dict(payload.get("usage") or {}),
                        error=str(payload.get("error") or ""),
                    )
                return DriveResult("committed", stop_reason=str(settled.result["stop_reason"]))
            if kind == "approval.requested":
                invocation_id = str(payload.get("invocation_id", ""))
                args = dict(payload.get("args") or {})
                if not args:
                    for call in payload.get("tool_calls") or []:
                        if str(call.get("id", "")) == invocation_id:
                            args = dict(call.get("args") or {})
                            break
                pending_turn = {
                    "tool_calls": list(payload.get("tool_calls") or []),
                    "text": str(payload.get("text") or ""),
                    "turn": int(payload.get("turn", 0) or 0),
                    "args_digest": str(payload.get("args_digest", "")),
                    "invocation_id": invocation_id,
                }
                if isinstance(payload.get("checkpoint"), dict):
                    pending_turn["checkpoint"] = payload["checkpoint"]
                pending_tool = {
                    "invocation_id": invocation_id,
                    "tool": str(payload.get("tool", "")),
                    "args": args,
                    "args_digest": str(payload.get("args_digest", "")),
                }
                async with self.factory.begin() as session:
                    await store.wait_for_approval(
                        session,
                        claim=claim,
                        generation=generation,
                        invocation_id=invocation_id,
                        tool=pending_tool["tool"],
                        args_digest=pending_turn["args_digest"],
                        scope=str(payload.get("scope") or ""),
                        pending_turn=pending_turn,
                        pending_tool=pending_tool,
                    )
                return DriveResult("waiting_approval")
            if kind not in ALLOWED_EVENTS:
                LOG.warning("ignoring unregistered agent event %s", kind)
                continue
            try:
                async with self.factory.begin() as session:
                    await store.append_event(
                        session,
                        claim=claim,
                        generation=generation,
                        kind=kind,
                        data=payload,
                    )
            except store.StaleClaim:
                # The gateway may have parked the run before its earlier
                # progress frames reached the scheduler.
                if await self._expert_wait_committed(claim):
                    return DriveResult("waiting_experts")
                raise

    async def _expert_wait_committed(self, claim: store.AgentClaim) -> bool:
        async with self.factory() as session:
            return await session.scalar(select(AgentRun.id).where(
                AgentRun.id == claim.run_id,
                AgentRun.fencing_token == claim.fencing_token,
                AgentRun.status == "interrupted",
                AgentRun.error_code == "awaiting_experts",
            )) is not None

    async def _approval_is_valid(
        self, claim: store.AgentClaim, pending_tool: dict
    ) -> bool:
        approval_id = str(pending_tool.get("approval_id") or "")
        if not approval_id:
            return False
        async with self.factory() as session:
            approval = await session.get(AgentApproval, approval_id)
        if approval is None:
            return False
        return (
            approval.run_id == claim.run_id
            and approval.user_id == claim.user_id
            and approval.session_id == claim.session_id
            and approval.tool == str(pending_tool.get("tool") or "")
            and approval.invocation_id == str(pending_tool.get("invocation_id") or "")
            and approval.args_digest == str(pending_tool.get("args_digest") or "")
            and approval.args_digest == tools.digest_args(pending_tool.get("args") or {})
            and approval.status == "approved"
        )

    async def _keep_lease(self, claim: store.AgentClaim) -> None:
        interval = min(1.0, get_settings().agent_lease_seconds / 3)
        while True:
            await asyncio.sleep(interval)
            async with self.factory.begin() as session:
                if not await store.heartbeat(session, claim=claim):
                    return

    async def _sync_task(self, claim: store.AgentClaim) -> None:
        """Map a child run's terminal facts onto its M6 task and parent."""

        async with self.factory.begin() as session:
            await scope(session, claim.user_id)
            task = await session.scalar(
                select(AgentTask).where(
                    AgentTask.run_id == claim.run_id, AgentTask.parent_id.is_not(None),
                    AgentTask.status.not_in(TERMINAL_TASK_STATES),
                )
            )
            if task is None:
                return
            run = await session.get(AgentRun, claim.run_id)
            if run is None:
                return
            multi.record_run_result(task, run)
            result = run.result or {}
            if result:
                await multi.record_budget(
                    session,
                    task_id=task.id,
                    run_id=run.id,
                    attempt=run.attempts,
                    usage=result.get("usage") or {},
                )
            if task.parent_id:
                await multi.refresh_parent(
                    session, user_id=claim.user_id, parent_id=task.parent_id
                )

    async def _history(self, claim: store.AgentClaim) -> list[dict]:
        through_seq = claim.payload.get("input_message_seq")
        if not isinstance(through_seq, int):
            # Older queued turns did not record which history row was theirs.
            # Their durable input is the unambiguous prompt for recovery.
            return [{"role": "user", "content": claim.text}]
        async with self.factory() as session:
            epoch = await read_scope(session, claim.user_id, DELETION)
            identity = await store.get_session(session, claim.user_id, claim.session_id)
            private_snapshot = claim.payload.get("personal_snapshot")
            state = identity.context_memory if identity and not private_snapshot else None
            if state and await session.scalar(select(AgentRun.id).where(
                AgentRun.user_id == claim.user_id, AgentRun.session_id == claim.session_id,
                AgentRun.payload["personal_snapshot"].as_string().is_not(None),
                AgentRun.payload["personal_history_confined"].as_boolean().is_distinct_from(True),
            ).limit(1)):
                state = None
            memory = agent_context.memory_message(state, epoch=epoch)
            rows = await store.read_messages(
                session,
                user_id=claim.user_id,
                session_id=claim.session_id,
                limit=self.config.history_limit + 40,
                latest=True,
                through_seq=through_seq,
                model_run_id=claim.run_id,
                model_personal_snapshot=private_snapshot,
            )
            if epoch:
                sources = {row.run_id for row in rows if row.run_id}
                active_inputs = set(await session.scalars(select(AgentRun.id).where(
                    AgentRun.id.in_(sources), AgentRun.user_id == claim.user_id,
                    AgentRun.input_epoch == epoch,
                )))
                rows = [row for row in rows if row.run_id in active_inputs]
            messages = []
            for row in rows:
                if row.role not in ("user", "assistant"):
                    continue
                text = row.content
                if memory and row.role == "user" and row.message_seq != through_seq:
                    text = agent_context.current_constraints_only(text, state)
                if text.strip():
                    messages.append({"role": row.role, "content": text})
            recent = messages[-self.config.history_limit:]
            excerpt = agent_context.extract_prior_user_context(
                messages[:-self.config.history_limit]
            )
            return [item for item in (memory, excerpt) if item] + recent

    async def _fail(self, claim: store.AgentClaim, reason: str, *, retry: bool) -> None:
        try:
            async with self.factory.begin() as session:
                await store.fail_claim(session, claim=claim, reason=reason, retry=retry)
        except Exception:
            LOG.exception("failed to record run failure")

    async def _retire(self, slot, reason: str) -> None:
        if not slot.terminal:
            self.pool.drain(slot, reason)
        process = self.processes.pop(slot.slot_id, None)
        try:
            if process is not None:
                await process.stop()
        finally:
            if not slot.terminal:
                self.pool.terminate(slot)
                await self._persist_slot(slot)

    async def _persist_slot(self, slot) -> None:
        async with self.factory.begin() as session:
            if slot.session_id is not None:
                owner = await session.get(AgentSession, slot.session_id)
                if owner is None:
                    return
                await scope(session, owner.user_id)
                # Deletion holds the same lock while removing bound slots.
                if await session.get(AgentSession, slot.session_id, populate_existing=True) is None:
                    return
            state = {
                "state": slot.state, "generation": slot.generation, "session_id": slot.session_id,
                "run_id": slot.run_id, "pid": slot.pid, "fencing_token": slot.fencing_token,
                "restarts": slot.restarts, "diagnostics": dict(slot.diagnostics),
                "state_changed_at": _now(),
            }
            await session.execute(
                dialect_insert(session, AgentRuntimeSlot).values(slot_id=slot.slot_id, **state)
                .on_conflict_do_update(index_elements=[AgentRuntimeSlot.slot_id], set_=state)
            )

    async def wait_idle(self, timeout: float = 30.0) -> None:
        deadline = time.monotonic() + timeout
        while self.tasks and time.monotonic() < deadline:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)
            await asyncio.sleep(0)


def _cli_env() -> dict:
    import os

    required = {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR", "PYTHONPATH"}
    env = {name: value for name, value in os.environ.items() if name.upper() in required}
    settings = get_settings()
    env.update({
        "PYTHONUNBUFFERED": "1",
        "PYTHONUTF8": "1",
        "AGENT_MAX_TURNS": str(settings.agent_max_turns),
        "AI_MAX_PROMPT_CHARS": str(settings.ai_max_prompt_chars),
    })
    return env


def _sandbox_cli_env(settings) -> dict:
    """Environment for the sandboxed CLI: nothing secret, only what it needs.

    The scheduler relays gateway traffic over the inherited JSONL pipes. The
    runtime receives neither an HTTP capability nor provider credentials.
    """

    runtime = Path(str(getattr(settings, "agent_sandbox_runtime", "") or ""))
    import os

    # The staged runtime is not a venv; dependencies come from the copied
    # site-packages, so both entries must be on PYTHONPATH.
    return {
        "PYTHONPATH": os.pathsep.join([str(runtime / "backend"), str(_sandbox_site(runtime))]),
        "PYTHONUNBUFFERED": "1",
        "PYTHONUTF8": "1",
        "AGENT_MAX_TURNS": str(settings.agent_max_turns),
        "AI_MAX_PROMPT_CHARS": str(settings.ai_max_prompt_chars),
    }


def _sandbox_site(runtime: Path) -> Path:
    installed = runtime / "python" / "Lib" / "site-packages"
    return installed if installed.is_dir() else runtime / "site-packages"


def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


async def run_scheduler(factory: async_sessionmaker | None = None) -> None:
    from app.core.database import SessionFactory

    scheduler = AgentScheduler(factory or SessionFactory)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows
            pass
    runner = asyncio.create_task(scheduler.run_forever())
    stopper = asyncio.create_task(stop.wait())
    done, _ = await asyncio.wait({runner, stopper}, return_when=asyncio.FIRST_COMPLETED)
    await scheduler.shutdown()
    runner.cancel()
    await asyncio.gather(runner, stopper, return_exceptions=True)


def main() -> None:
    logs.configure("scheduler")
    settings = get_settings()
    if not settings.agent_runtime_enabled:
        raise SystemExit(
            "Agent scheduler is disabled. Set AGENT_RUNTIME_ENABLED=true to run it."
        )
    asyncio.run(run_scheduler())


if __name__ == "__main__":
    main()
