"""Per-session agent CLI.

The scheduler spawns one process per active session. The process speaks the
frozen Runtime JSONL v1 frames on stdio: stdout carries protocol frames only,
stderr carries logs. It loads no user history at warm-up, receives the session
and capability only in ``runtime.bind``, and reports ACK separately from
``run.settled``.

The CLI never holds provider credentials: model and tool calls go through the
internal gateway with a short-lived capability.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import threading
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import get_settings
from app.runtime.agent import context as agent_context
from app.runtime.agent import model as model_gateway
from app.runtime.agent import pipe_gateway
from app.runtime.agent import tools as tool_registry

MAX_FRAME = 1_048_576
PROTOCOL = 1
RECOVERABLE_TOOL_ERRORS = {
    "invalid_args", "unknown_tool", "delegation_unavailable", "queue_full",
    "file_version_conflict", "file_not_found", "model_data_unavailable",
}
TRANSIENT_TOOL_ERRORS = {"gateway_unreachable", "tool_timeout"}


def log(message: str, **fields: Any) -> None:
    print(json.dumps({"log": message, **fields}, ensure_ascii=False), file=sys.stderr, flush=True)


def send_frame(frame: dict) -> None:
    print(json.dumps(frame, ensure_ascii=False), flush=True)


def emit(kind: str, payload: dict, *, run: dict | None = None, seq: int = 0) -> None:
    frame = {
        "v": 1,
        "type": "event",
        "kind": kind,
        "payload": payload,
        "local_seq": seq,
        "run_id": (run or {}).get("run_id"),
        "attempt": (run or {}).get("attempt", 0),
        "runtime_generation": (run or {}).get("runtime_generation", 0),
    }
    send_frame(frame)


SID_PATTERN = re.compile(r"^s-[0-9]+$")
CID_PATTERN = re.compile(r"^c-[0-9]+$")


def respond(request_id: str, *, ok: bool, result: dict | None = None, error: dict | None = None):
    frame = {"v": 1, "type": "response", "id": request_id, "ok": ok}
    if ok:
        frame["result"] = result or {}
    else:
        frame["error"] = error or {"code": "handler_error", "message": "unknown error"}
    send_frame(frame)


class Gateway:
    def __init__(self, base_url: str, capability: str, session_id: str = "", transport=None):
        self.base_url = base_url.rstrip("/")
        self.capability = capability
        self.session_id = session_id
        self.transport = transport

    def _client(self, *, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            headers={"X-Agent-Capability": self.capability},
            timeout=timeout,
            trust_env=False,
            transport=self.transport,
        )

    async def tool(
        self,
        name: str,
        args: dict,
        *,
        invocation_id: str | None = None,
        approval_id: str | None = None,
        args_digest: str | None = None,
        approved: bool = False,
        continuation: dict | None = None,
    ) -> dict:
        body: dict[str, Any] = {"name": name, "args": args}
        if self.session_id:
            body["session_id"] = self.session_id
        if invocation_id:
            body["invocation_id"] = invocation_id
        if approval_id:
            body["approval_id"] = approval_id
        if args_digest:
            body["args_digest"] = args_digest
        if approved:
            body["approved"] = True
        if continuation is not None:
            body["continuation"] = continuation
        try:
            async with self._client(timeout=60) as client:
                response = await client.post("/internal/agent/tools/invoke", json=body)
                response.raise_for_status()
                result = response.json()
                if isinstance(result, dict):
                    return result
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            code = {401: "claim_lost", 403: "permission_revoked", 409: "claim_lost"}.get(
                status, "gateway_error",
            )
            return {
                "ok": False, "code": code, "message": f"HTTP {status}",
            }
        except httpx.RequestError:
            return {"ok": False, "code": "gateway_unreachable"}
        except ValueError:
            pass
        return {"ok": False, "code": "invalid_tool_response"}

    async def stream_model(self, messages: list[dict], tools: list[dict]) -> AsyncIterator[dict]:
        async with self._client(timeout=120) as client:
            async with client.stream(
                "POST", "/internal/agent/model/complete",
                json={"messages": messages, "tools": tools},
            ) as response:
                response.raise_for_status()
                async for frame in model_gateway.iter_sse_data(response):
                    if frame == "[DONE]":
                        return
                    event = json.loads(frame)
                    if not isinstance(event, dict):
                        raise ValueError("Expected an object in the model stream")
                    yield event
        raise httpx.RemoteProtocolError("Gateway stream closed before completion")

    async def checkpoint(self, checkpoint: dict) -> None:
        async with self._client(timeout=30) as client:
            response = await client.post("/internal/agent/checkpoint", json=checkpoint)
            response.raise_for_status()


@dataclass
class _Run:
    identity: dict
    history: list[dict]
    initial_messages: int
    seq: int = 0
    usage: dict[str, int] = field(
        default_factory=lambda: {"input_tokens": 0, "output_tokens": 0}
    )
    citations: list[dict] = field(default_factory=list)
    summary: list[str] = field(default_factory=list)
    seen_calls: set[str] = field(default_factory=set)

    def checkpoint(self, next_turn: int) -> dict:
        return {
            "next_turn": next_turn,
            "history": self.history[self.initial_messages:],
            "usage": self.usage,
            "citations": self.citations,
            "summary": self.summary,
            "seen_calls": sorted(self.seen_calls),
        }

    def restore(self, checkpoint: dict) -> None:
        self.history.extend(checkpoint["history"])
        self.usage.update(checkpoint["usage"])
        self.citations.extend(checkpoint["citations"])
        self.summary = list(checkpoint.get("summary") or [])
        self.seen_calls.update(checkpoint.get("seen_calls") or [])
        for message in checkpoint["history"]:
            if message.get("tool_calls"):
                self.seen_calls.update(_tool_ids(message["tool_calls"]))

    def compact(self) -> None:
        recent, self.summary = agent_context.compact_turn(
            self.history[self.initial_messages:], self.summary, get_settings().ai_max_prompt_chars,
        )
        self.history[self.initial_messages:] = recent

    def event(self, kind: str, payload: dict) -> None:
        self.seq += 1
        emit(kind, payload, run=self.identity, seq=self.seq)

    def settle(self, reason: str, *, text: str = "", error: str = "", turns: int = 0) -> None:
        if reason == "completed":
            self.event("message.completed", {
                "turn": "final", "text": text, "citation_count": len(self.citations),
            })
        payload = {
            "stop_reason": reason,
            "message": {"text": text, "citations": self.citations if text else []},
            "usage": self.usage,
            "turns": turns,
        }
        if error:
            payload["error"] = error
        self.event("run.settled", payload)

    async def read_model(
        self, gateway: Gateway, definitions: list[dict], turn: int
    ) -> tuple[str, list[dict], dict]:
        text: list[str] = []
        calls: list[dict] = []
        done = None
        prompt = agent_context.pack(
            self.history, get_settings().ai_max_prompt_chars,
            summary=self.summary, citations=self.citations,
        )
        async for event in gateway.stream_model(prompt, definitions):
            if done is not None:
                raise ValueError("Unexpected event after model completion")
            match event.get("type"):
                case "delta":
                    chunk = str(event.get("text") or "")
                    if chunk:
                        text.append(chunk)
                        self.event("message.delta", {"text": chunk, "turn": turn})
                case "tool_call":
                    calls.append(event)
                case "done":
                    done = event
        if done is None:
            raise ValueError("Missing model completion event")
        for key in self.usage:
            self.usage[key] += int((done.get("usage") or {}).get(key) or 0)
        return "".join(text), calls, done

    async def execute_tools(
        self,
        gateway: Gateway,
        calls: list[dict],
        turn: int,
        text: str,
        *,
        start: int = 0,
        approval: dict | None = None,
    ) -> bool:
        self.event(
            "tool.requested",
            {"invocation_ids": [call["id"] for call in calls[start:]], "turn": turn},
        )
        for index, call in enumerate(calls[start:], start=start):
            call_id, name, args = call["id"], call["name"], call["args"]
            digest = tool_registry.digest_args(args)
            approved = approval is not None and approval["invocation_id"] == call_id
            spec = tool_registry.TOOLS.get(name)
            if spec is not None and spec.side_effect == "write" and not approved:
                self.event("approval.requested", {
                    "invocation_id": call_id,
                    "tool": name,
                    "args_digest": digest,
                    "scope": spec.scope,
                    "args": args,
                    "tool_calls": calls,
                    "text": text,
                    "turn": turn,
                    "checkpoint": {**self.checkpoint(turn + 1), "index": index},
                })
                return False
            call_kwargs = dict(
                invocation_id=call_id,
                approval_id=approval["approval_id"] if approved else None,
                args_digest=digest if approved else None,
                approved=approved,
                continuation={
                    "turn": turn, "tool_calls": calls, "text": text,
                    "checkpoint": {**self.checkpoint(turn + 1), "index": index},
                } if name == "delegate_experts" else None,
            )
            result = await gateway.tool(name, args, **call_kwargs)
            if (
                spec is not None and spec.side_effect == "read"
                and result.get("code") in TRANSIENT_TOOL_ERRORS
            ):
                result = await gateway.tool(name, args, **call_kwargs)
            ok = bool(result.get("ok"))
            payload = result.get("result") or {}
            if ok and name == "delegate_experts" and payload.get("waiting"):
                self.event("run.parked", {"team_id": payload["team_id"]})
                return False  # The gateway durably parked the parent run.
            self.event("tool.completed", {
                "invocation_id": call_id,
                "status": "succeeded" if ok else "failed",
                "tool": name,
                "args_digest": digest,
                "error": None if ok else result.get("code", "tool_error"),
            })
            if not ok:
                error = str(result.get("code") or "tool_error")
                if error in RECOVERABLE_TOOL_ERRORS:
                    self.history.append(model_gateway.tool_result_message(call_id, name, {
                        "error": error, "message": str(result.get("message") or "")[:500],
                        **(result.get("details") or {}),
                    }))
                    continue
                reason = "budget_exhausted" if error == "budget_exhausted" else "failed"
                self.settle(reason, error=error, turns=turn + 1)
                return False
            bounded_result = agent_context.compact_result(payload, tool=name)
            if result_ref := result.get("result_ref"):
                bounded_result = {**bounded_result, "result_ref": result_ref}
            if result_status := result.get("result_status"):
                bounded_result = {**bounded_result, "result_status": result_status}
            self.history.append(model_gateway.tool_result_message(call_id, name, bounded_result))
            references = result.get("evidence_refs")
            if references is None:  # Compatibility with older gateways and fixtures.
                references = (
                payload.get("items", []) if name in {"search_evidence", "get_evidence"} else []
                )
            if result.get("evidence_refs") is None and name == "delegate_experts":
                references = [
                    {"evidence_id": evidence_id}
                    for task in payload.get("children", [])
                    for evidence_id in task.get("citations", [])
                ]
            for item in references or []:
                if (
                    isinstance(item, dict) and item.get("evidence_id")
                    and len(self.citations) < agent_context.MAX_EVIDENCE_REFS
                    and not any(ref["evidence_id"] == item["evidence_id"] for ref in self.citations)
                ):
                    self.citations.append({
                        "evidence_id": item["evidence_id"],
                        "source_name": item.get("source_name"),
                        "source_type": item.get("source_type"),
                    })
        return True


def _tool_ids(calls: list[dict]) -> set[str]:
    ids: set[str] = set()
    for call in calls:
        if not isinstance(call, dict):
            raise ValueError("Expected a tool intent object")
        call_id = call.get("id")
        if (
            not isinstance(call_id, str)
            or not call_id
            or call_id in ids
            or not isinstance(call.get("name"), str)
            or not isinstance(call.get("args"), dict)
        ):
            raise ValueError("Invalid or duplicate tool intent")
        ids.add(call_id)
    return ids


async def run_turn(
    run: dict,
    messages: list[dict],
    gateway: Gateway,
    *,
    pending_tool: dict | None = None,
    pending_turn: dict | None = None,
    checkpoint: dict | None = None,
    pending_delegation: dict | None = None,
) -> None:
    state = _Run(run, list(messages), len(messages))
    definitions = tool_registry.definitions(
        personal_read_enabled=bool(run.get("personal_read_enabled"))
    )
    max_turns = min(get_settings().agent_max_turns, int(run.get("max_turns") or 12))
    start_turn = 0

    if checkpoint and not (pending_tool or pending_turn or pending_delegation):
        try:
            start_turn = int(checkpoint["next_turn"])
            if not 0 < start_turn < max_turns:
                raise ValueError("Checkpoint turn exceeds the run budget")
            state.restore(checkpoint)
        except (TypeError, ValueError, KeyError):
            state.settle("failed", error="invalid_run_checkpoint")
            return

    if pending_tool or pending_turn or pending_delegation:
        try:
            pending = pending_tool or pending_delegation
            if pending_delegation and not pending_tool:
                pending_turn = pending_delegation["turn"]
            calls = list(pending_turn["tool_calls"])
            state.seen_calls.update(_tool_ids(calls))
            turn = int(pending_turn["turn"])
            checkpoint = pending_turn.get("checkpoint")
            text = str(pending_turn.get("text") or "")
            call_id = pending["invocation_id"]
            call = next(call for call in calls if call["id"] == call_id)
            if (
                tool_registry.digest_args(call["args"]) != pending["args_digest"]
                or not 0 <= turn < max_turns
                or (pending_delegation and not pending_tool and call["name"] != "delegate_experts")
                or (pending_tool is not None and (
                    not pending_tool.get("approval_id")
                    or call["name"] != pending_tool["tool"]
                    or tool_registry.digest_args(pending_tool["args"]) != pending["args_digest"]
                ))
            ):
                raise ValueError("Stored continuation does not match the tool invocation")
            index = 0
            if checkpoint is None:
                # Legacy checkpoints paused before executing any tool in this turn.
                state.history.append({"role": "assistant", "content": text, "tool_calls": calls})
            else:
                index = int(checkpoint["index"])
                if index < 0 or calls[index]["id"] != call_id:
                    raise ValueError("Approval does not match the checkpoint position")
                state.restore(checkpoint)
        except (TypeError, ValueError, KeyError, IndexError, StopIteration):
            state.settle("failed", error="invalid_approval_checkpoint")
            return
        if not await state.execute_tools(
            gateway, calls, turn, text, start=index, approval=pending_tool,
        ):
            return
        start_turn = turn + 1
        state.compact()
        try:
            await gateway.checkpoint(state.checkpoint(start_turn))
        except httpx.HTTPError:
            state.settle("failed", error="checkpoint_unavailable", turns=start_turn)
            return

    for turn in range(start_turn, max_turns):
        try:
            text, calls, done = await state.read_model(gateway, definitions, turn)
            ids = _tool_ids(calls)
            if state.seen_calls & ids:
                raise ValueError("Model reused a tool invocation ID in this run")
            state.seen_calls.update(ids)
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            log("model.failed", error=type(exc).__name__)
            state.settle("failed", error="model_gateway_failed", turns=turn + 1)
            return

        reason = str(done.get("stop_reason") or "")
        if reason == "completed" and not calls and text.strip():
            state.settle(reason, text=text, turns=turn + 1)
            return
        if reason != "tool_calls" or not calls:
            error = done.get("error") or reason
            if reason in {"", "completed", "tool_calls"}:
                error = "invalid_model_completion"
            state.settle(
                reason if reason in {"output_truncated", "budget_exhausted"} else "failed",
                error=str(error),
                turns=turn + 1,
            )
            return
        if turn + 1 == max_turns:
            break
        state.history.append({"role": "assistant", "content": text, "tool_calls": calls})
        if not await state.execute_tools(gateway, calls, turn, text):
            return
        state.compact()
        try:
            await gateway.checkpoint(state.checkpoint(turn + 1))
        except httpx.HTTPError:
            state.settle("failed", error="checkpoint_unavailable", turns=turn + 1)
            return

    state.settle("budget_exhausted", turns=max_turns)


async def serve(*, warm: bool) -> int:
    log("cli.start", warm=warm, pid=__import__("os").getpid())
    emit("runtime.ready", {"protocol": PROTOCOL, "warm": warm})
    bound: dict | None = None
    session_affinity: str | None = None
    gateway: Gateway | None = None
    transport = pipe_gateway.Transport(send_frame)
    task: asyncio.Task | None = None

    def start_task(coro) -> asyncio.Task:
        return asyncio.create_task(coro)

    loop = asyncio.get_running_loop()
    # ProactorEventLoop on Windows has no connect_read_pipe, so read stdin in a
    # thread and hand bytes to the loop. This works on Linux and Windows alike.
    queue: asyncio.Queue[bytes | None] = asyncio.Queue()

    def pump() -> None:
        stream = sys.stdin.buffer
        while True:
            line = stream.readline(MAX_FRAME + 1)
            if not line:
                loop.call_soon_threadsafe(queue.put_nowait, None)
                return
            loop.call_soon_threadsafe(queue.put_nowait, line)

    threading.Thread(target=pump, name="agent-cli-stdin", daemon=True).start()

    while True:
        line = await queue.get()
        if line is None:
            break
        if len(line) > MAX_FRAME:
            respond(
                "s-0",
                ok=False,
                error={"code": "frame_too_large", "message": "frame too large"},
            )
            return 2
        try:
            frame = json.loads(line.decode("utf-8", "strict"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            respond("s-0", ok=False, error={"code": "invalid_frame", "message": "invalid JSON"})
            continue
        if frame.get("type") == "gateway":
            if not CID_PATTERN.fullmatch(str(frame.get("id", ""))):
                continue
            await transport.receive(frame)
            continue
        if frame.get("type") != "request":
            continue
        request_id = str(frame.get("id", ""))
        if not SID_PATTERN.fullmatch(request_id):
            if 1 <= len(request_id) <= 128 and "\n" not in request_id and "\r" not in request_id:
                respond(request_id, ok=False, error={
                    "code": "invalid_id_space", "message": "scheduler request must use an s-<n> id",
                })
            continue
        method = frame.get("method")
        params = frame.get("params") or {}

        if method == "runtime.bind":
            if bound is not None or (
                session_affinity is not None and params.get("session_id") != session_affinity
            ):
                respond(request_id, ok=False, error={
                    "code": "duplicate_request", "message": "Runtime belongs to its first session",
                })
                continue
            bound = {
                "session_id": params.get("session_id"),
                "runtime_generation": params.get("runtime_generation"),
                "run_id": params.get("run_id"),
                "attempt": params.get("attempt"),
                "api_base": params.get("api_base"),
                "capability": params.get("capability"),
                "messages": params.get("messages") or [],
            }
            gateway = Gateway(
                bound["api_base"], bound["capability"], bound["session_id"] or "",
                transport=transport if params.get("gateway_pipe") else None,
            )
            respond(request_id, ok=True, result={"session_id": bound["session_id"]})
        elif method == "run.start":
            if bound is None or gateway is None:
                respond(
                    request_id,
                    ok=False,
                    error={"code": "not_ready", "message": "bind before run.start"},
                )
                continue
            if task is not None:
                respond(request_id, ok=False, error={
                    "code": "run_busy", "message": "Runtime already accepted a run",
                })
                continue
            if any(
                bound.get(key) is not None and params.get(key, bound[key]) != bound[key]
                for key in ("run_id", "attempt", "runtime_generation")
            ):
                respond(request_id, ok=False, error={
                    "code": "stale_generation", "message": "Run differs from the bound identity",
                })
                continue
            run = {
                "run_id": params.get("run_id"),
                "attempt": int(params.get("attempt", 1)),
                "runtime_generation": bound["runtime_generation"],
                "max_turns": params.get("max_turns", 12),
                "personal_read_enabled": params.get("personal_read_enabled") is True,
            }
            respond(request_id, ok=True, result={"accepted": True})
            task = start_task(
                run_turn(
                    run,
                    bound["messages"],
                    gateway,
                    pending_tool=params.get("pending_tool") or None,
                    pending_turn=params.get("pending_turn") or None,
                    checkpoint=params.get("checkpoint") or None,
                    pending_delegation=params.get("pending_delegation") or None,
                )
            )
        elif method == "runtime.reset":
            if bound is None or task is None or any(
                bound.get(key) != params.get(key)
                for key in ("run_id", "session_id", "runtime_generation")
            ):
                respond(request_id, ok=False, error={
                    "code": "stale_generation",
                    "message": "Reset requires the current run identity",
                })
                continue
            await task
            session_affinity = bound["session_id"]
            bound = gateway = task = None
            respond(request_id, ok=True, result={"reset": True})
        elif method == "runtime.ping":
            respond(request_id, ok=True, result={"pong": True, "bound": bound is not None})
        elif method == "run.cancel":
            if params.get("run_id") and params["run_id"] != (bound or {}).get("run_id"):
                respond(request_id, ok=False, error={
                    "code": "invalid_params", "message": "The run is not bound to this runtime",
                })
                continue
            if task is not None:
                task.cancel()
            respond(request_id, ok=True, result={"cancelled": task is not None})
        elif method == "runtime.shutdown":
            if task is not None:
                task.cancel()
            respond(request_id, ok=True, result={"stopping": True})
            break
        else:
            respond(
                request_id,
                ok=False,
                error={"code": "unknown_method", "message": f"unknown method: {method}"},
            )
    if task is not None:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="LifeLens agent CLI")
    parser.add_argument("--warm", action="store_true", help="start empty and wait for bind")
    args = parser.parse_args()
    # Runtime JSONL is UTF-8 even when redirected Windows pipes use a local code page.
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.stderr.reconfigure(encoding="utf-8")
    code = asyncio.run(serve(warm=args.warm))
    sys.stdout.flush()
    sys.stderr.flush()
    # The stdin pump thread stays blocked in readline; normal interpreter
    # finalization can fault on Windows while it owns the stdin buffer. The
    # process has already flushed its frames, so exit the process directly.
    import os

    os._exit(code)


if __name__ == "__main__":
    raise SystemExit(main())
