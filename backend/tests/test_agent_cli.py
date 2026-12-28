"""End-to-end test of the real CLI process against a stub gateway.

Proves: warm handshake, bind, ACK, streamed deltas, a tool call through the
internal gateway, and a settled message with citations. No database or model
provider is involved in the CLI process itself.
"""

import asyncio
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.runtime.agent import capability, tools
from app.runtime.agent import context as agent_context

BACKEND_ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]


def test_context_budget_keeps_current_question_tool_pair_and_evidence_id():
    result = agent_context.compact_result({"items": [
        {"evidence_id": "synthetic-id", "content": "事实" * 5000},
    ]})
    assert result["items"][0]["evidence_id"] == "synthetic-id"
    assert result["truncated"] is True
    messages = [
        {"role": "user", "content": "旧输入" * 500},
        {"role": "assistant", "content": "旧回答" * 500},
        {"role": "user", "content": "引用原文，不猜经历。"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "call", "name": "search"}]},
        {"role": "tool", "content": json.dumps(result, ensure_ascii=False), "tool_call_id": "call"},
    ]
    retained = agent_context.pack(messages, 2000)
    assert retained == messages[2:]
    summary = agent_context.extract_prior_user_context(messages[:1])
    assert summary["role"] == "user"
    assert len(summary["content"].encode("utf-8")) < 600


class StubGateway(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    model_calls = 0
    auth_headers: list[str] = []
    fail_model = False
    done_error = ""

    def log_message(self, *args):  # silence test output
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        StubGateway.auth_headers.append(self.headers.get("X-Agent-Capability", ""))
        if self.path.endswith("/checkpoint"):
            self._send(200, b'{"ok": true}', "application/json")
            return
        if self.path.endswith("/model/complete"):
            if StubGateway.fail_model:
                self._send(503, b'{"detail": "down"}', "application/json")
                return
            StubGateway.model_calls += 1
            if StubGateway.done_error:
                events = [{
                    "type": "done",
                    "stop_reason": "model_unavailable",
                    "error": StubGateway.done_error,
                    "usage": {},
                }]
                body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
                body += "data: [DONE]\n\n"
                self._send(200, body.encode(), "text/event-stream")
                return
            if StubGateway.model_calls == 1:
                events = [
                    {"type": "tool_call", "id": "call-1", "name": "search_evidence",
                     "args": {"query": "Docker"}},
                    {"type": "done", "stop_reason": "tool_calls", "usage": {}},
                ]
            else:
                events = [
                    {"type": "delta", "text": "final "},
                    {"type": "delta", "text": "答案"},
                    {"type": "done", "stop_reason": "completed", "usage": {"output_tokens": 2}},
                ]
            body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
            body += "data: [DONE]\n\n"
            self._send(200, body.encode(), "text/event-stream")
            return
        if self.path.endswith("/tools/invoke"):
            assert payload["name"] == "search_evidence"
            result = {"items": [{"evidence_id": "e1", "content": "Docker work"}]}
            self._send(200, json.dumps({"ok": True, "result": result}).encode(), "application/json")
            return
        self._send(404, b"{}", "application/json")


def start_stub() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), StubGateway)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


async def talk(process, frame: dict) -> dict:
    process.stdin.write((json.dumps(frame) + "\n").encode())
    await process.stdin.drain()
    line = await asyncio.wait_for(process.stdout.readline(), timeout=10)
    return json.loads(line)


async def test_cli_warm_bind_runs_a_tool_and_settles():
    StubGateway.model_calls = 0
    StubGateway.auth_headers = []
    StubGateway.fail_model = False
    StubGateway.done_error = ""
    server, base = start_stub()
    token = capability.issue(
        user_id="u1", session_id="s1", run_id="r1", attempt=1, runtime_generation=2,
        fencing_token=1,
    )
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-u",
        "-m",
        "app.runtime.agent.cli",
        "--warm",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(BACKEND_ROOT),
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
    )
    try:
        ready = json.loads(await asyncio.wait_for(process.stdout.readline(), timeout=20))
        assert ready["kind"] == "runtime.ready"

        bound = await talk(
            process,
            {
                "v": 1,
                "type": "request",
                "id": "s-1",
                "method": "runtime.bind",
                "params": {
                    "session_id": "s1",
                    "runtime_generation": 2,
                    "api_base": base,
                    "capability": token,
                    "messages": [{"role": "user", "content": "Docker 证据"}],
                },
            },
        )
        assert bound["ok"] is True

        accepted = await talk(
            process,
            {
                "v": 1,
                "type": "request",
                "id": "s-2",
                "method": "run.start",
                "params": {"run_id": "r1", "attempt": 1, "runtime_generation": 2},
            },
        )
        assert accepted["result"] == {"accepted": True}

        events = []
        while True:
            line = await asyncio.wait_for(process.stdout.readline(), timeout=20)
            assert line.endswith(b"\n") and not line.endswith(b"\r\n")
            frame = json.loads(line)
            events.append(frame)
            if frame.get("kind") == "run.settled":
                break
        kinds = [frame["kind"] for frame in events]
        assert "message.delta" in kinds
        assert "tool.requested" in kinds
        assert "tool.completed" in kinds
        settled = events[-1]["payload"]
        assert settled["stop_reason"] == "completed"
        assert settled["message"]["text"] == "final 答案"
        assert settled["message"]["citations"] == [
            {"evidence_id": "e1", "source_name": None, "source_type": None}
        ]
        assert StubGateway.model_calls == 2
        assert all(value == token for value in StubGateway.auth_headers)

        stopped = await talk(
            process,
            {"v": 1, "type": "request", "id": "s-3", "method": "runtime.shutdown", "params": {}},
        )
        assert stopped["result"]["stopping"] is True
        assert await asyncio.wait_for(process.wait(), timeout=10) == 0
    finally:
        server.shutdown()
        if process.returncode is None:
            process.kill()
            await process.wait()


async def test_cli_settles_failed_when_gateway_is_down():
    StubGateway.model_calls = 0
    StubGateway.fail_model = True
    server, base = start_stub()
    token = capability.issue(
        user_id="u1", session_id="s1", run_id="r1", attempt=1, runtime_generation=2,
        fencing_token=1,
    )
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-u",
        "-m",
        "app.runtime.agent.cli",
        "--warm",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(BACKEND_ROOT),
    )
    try:
        await asyncio.wait_for(process.stdout.readline(), timeout=20)
        await talk(
            process,
            {
                "v": 1,
                "type": "request",
                "id": "s-1",
                "method": "runtime.bind",
                "params": {
                    "session_id": "s1",
                    "runtime_generation": 2,
                    "api_base": base,
                    "capability": token,
                    "messages": [{"role": "user", "content": "x"}],
                },
            },
        )
        await talk(
            process,
            {
                "v": 1,
                "type": "request",
                "id": "s-2",
                "method": "run.start",
                "params": {"run_id": "r1", "attempt": 1, "runtime_generation": 2},
            },
        )
        while True:
            line = await asyncio.wait_for(process.stdout.readline(), timeout=20)
            frame = json.loads(line)
            if frame.get("kind") == "run.settled":
                break
        assert frame["payload"]["stop_reason"] == "failed"
        assert frame["payload"]["error"] == "model_gateway_failed"
    finally:
        server.shutdown()
        if process.returncode is None:
            process.kill()
            await process.wait()


async def test_cli_settles_failed_for_a_model_done_error():
    StubGateway.model_calls = 0
    StubGateway.fail_model = False
    StubGateway.done_error = "rate_limit"
    server, base = start_stub()
    token = capability.issue(
        user_id="u1", session_id="s1", run_id="r1", attempt=1, runtime_generation=2,
        fencing_token=1,
    )
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-u",
        "-m",
        "app.runtime.agent.cli",
        "--warm",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(BACKEND_ROOT),
    )
    try:
        await asyncio.wait_for(process.stdout.readline(), timeout=20)
        await talk(
            process,
            {
                "v": 1,
                "type": "request",
                "id": "s-1",
                "method": "runtime.bind",
                "params": {
                    "session_id": "s1",
                    "runtime_generation": 2,
                    "api_base": base,
                    "capability": token,
                    "messages": [{"role": "user", "content": "x"}],
                },
            },
        )
        await talk(
            process,
            {
                "v": 1,
                "type": "request",
                "id": "s-2",
                "method": "run.start",
                "params": {"run_id": "r1", "attempt": 1, "runtime_generation": 2},
            },
        )
        while True:
            frame = json.loads(await asyncio.wait_for(process.stdout.readline(), timeout=20))
            if frame.get("kind") == "run.settled":
                break
        assert frame["payload"]["stop_reason"] == "failed"
        assert frame["payload"]["error"] == "rate_limit"
    finally:
        StubGateway.done_error = ""
        server.shutdown()
        if process.returncode is None:
            process.kill()
            await process.wait()


# --- M5 write-tool approval barrier and recovery -----------------------------


class ApprovalStubGateway(StubGateway):
    model_calls = 0
    model_history: list[dict] = []
    tool_bodies: list[dict] = []

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path.endswith("/checkpoint"):
            self._send(200, b'{"ok": true}', "application/json")
            return
        if self.path.endswith("/model/complete"):
            ApprovalStubGateway.model_calls += 1
            ApprovalStubGateway.model_history = payload["messages"]
            if ApprovalStubGateway.model_calls == 1:
                events = [
                    {
                        "type": "tool_call",
                        "id": "call-before",
                        "name": "search_evidence",
                        "args": {"query": "Docker"},
                    },
                    {
                        "type": "tool_call",
                        "id": "call-write",
                        "name": "save_career_note",
                        "args": {"title": "t", "content": "c"},
                    },
                    {"type": "tool_call", "id": "call-after", "name": "get_profile", "args": {}},
                    {"type": "done", "stop_reason": "tool_calls", "usage": {"input_tokens": 4}},
                ]
            else:
                events = [
                    {"type": "delta", "text": "saved"},
                    {"type": "done", "stop_reason": "completed", "usage": {"output_tokens": 1}},
                ]
            body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
            body += "data: [DONE]\n\n"
            self._send(200, body.encode(), "text/event-stream")
            return
        if self.path.endswith("/tools/invoke"):
            ApprovalStubGateway.tool_bodies.append(payload)
            result = (
                {"artifact_id": "a1", "title": "t", "evidence_count": 0}
                if payload["name"] == "save_career_note" else {"items": []}
            )
            self._send(
                200, json.dumps({"ok": True, "result": result}).encode(), "application/json"
            )
            return
        self._send(404, b"{}", "application/json")


def start_approval_stub() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), ApprovalStubGateway)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


async def spawn_cli():
    return await asyncio.create_subprocess_exec(
        sys.executable,
        "-u",
        "-m",
        "app.runtime.agent.cli",
        "--warm",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(BACKEND_ROOT),
    )


async def bind_and_start(process, base, token, *, extra=None):
    ready = json.loads(await asyncio.wait_for(process.stdout.readline(), timeout=20))
    assert ready["kind"] == "runtime.ready"
    await talk(
        process,
        {
            "v": 1,
            "type": "request",
            "id": "s-1",
            "method": "runtime.bind",
            "params": {
                "session_id": "s1",
                "runtime_generation": 2,
                "api_base": base,
                "capability": token,
                "messages": [{"role": "user", "content": "写一条笔记"}],
            },
        },
    )
    params = {"run_id": "r1", "attempt": 1, "runtime_generation": 2}
    if extra:
        params.update(extra)
    return await talk(
        process,
        {"v": 1, "type": "request", "id": "s-2", "method": "run.start", "params": params},
    )


async def stop_cli(process):
    await talk(
        process,
        {"v": 1, "type": "request", "id": "s-9", "method": "runtime.shutdown", "params": {}},
    )
    assert await asyncio.wait_for(process.wait(), timeout=10) == 0


async def test_cli_stops_at_approval_and_recovers_only_once():
    ApprovalStubGateway.model_calls = 0
    ApprovalStubGateway.tool_bodies = []
    server, base = start_approval_stub()
    token = capability.issue(
        user_id="u1", session_id="s1", run_id="r1", attempt=1, runtime_generation=2,
        fencing_token=1,
    )
    digest = tools.digest_args({"title": "t", "content": "c"})
    first = await spawn_cli()
    request = None
    try:
        accepted = await bind_and_start(first, base, token)
        assert accepted["result"] == {"accepted": True}
        events = []
        while True:
            frame = json.loads(await asyncio.wait_for(first.stdout.readline(), timeout=20))
            events.append(frame)
            if frame.get("kind") == "approval.requested":
                break
        assert "run.settled" not in [item["kind"] for item in events]
        request = events[-1]["payload"]
        assert request["invocation_id"] == "call-write"
        assert request["tool"] == "save_career_note"
        assert request["args_digest"] == digest
        assert request["scope"] == "agent.artifact.write"
        assert [item["id"] for item in request["tool_calls"]] == [
            "call-before", "call-write", "call-after",
        ]
        assert request["text"] == "" and request["turn"] == 0
        assert [body["invocation_id"] for body in ApprovalStubGateway.tool_bodies] == [
            "call-before",
        ]
        await stop_cli(first)
    finally:
        if first.returncode is None:
            first.kill()
            await first.wait()

    second = await spawn_cli()
    try:
        pending_tool = {
            "invocation_id": "call-write",
            "tool": "save_career_note",
            "args": {"title": "t", "content": "c"},
            "args_digest": digest,
            "approval_id": "ap-1",
        }
        pending_turn = {
            "invocation_id": "call-write",
            "tool_calls": request["tool_calls"],
            "text": request["text"],
            "turn": request["turn"],
            "args_digest": digest,
            "checkpoint": request["checkpoint"],
        }
        accepted = await bind_and_start(
            second,
            base,
            token,
            extra={"pending_tool": pending_tool, "pending_turn": pending_turn},
        )
        assert accepted["result"] == {"accepted": True}
        events = []
        while True:
            frame = json.loads(await asyncio.wait_for(second.stdout.readline(), timeout=20))
            events.append(frame)
            if frame.get("kind") == "run.settled":
                break
        kinds = [item["kind"] for item in events]
        assert "approval.requested" not in kinds  # 恢复不再触发审批
        assert kinds.count("tool.completed") == 2
        assert events[-1]["payload"]["stop_reason"] == "completed"
        assert events[-1]["payload"]["usage"] == {"input_tokens": 4, "output_tokens": 1}
        assert [body["invocation_id"] for body in ApprovalStubGateway.tool_bodies] == [
            "call-before", "call-write", "call-after",
        ]
        assert [
            entry["tool_call_id"] for entry in ApprovalStubGateway.model_history
            if entry["role"] == "tool"
        ] == ["call-before", "call-write", "call-after"]
        body = ApprovalStubGateway.tool_bodies[1]
        assert body["invocation_id"] == "call-write"
        assert body["approval_id"] == "ap-1"
        assert body["args_digest"] == digest
        assert body["approved"] is True
        await stop_cli(second)
    finally:
        server.shutdown()
        if second.returncode is None:
            second.kill()
            await second.wait()


class SlowStreamGateway(StubGateway):
    finish = threading.Event()

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        first = b'data: {"type":"delta","text":"First part"}\n\n'
        last = b'data: {"type":"done","stop_reason":"completed"}\n\ndata: [DONE]\n\n'
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(first) + len(last)))
        self.end_headers()
        self.wfile.write(first)
        self.wfile.flush()
        if self.finish.wait(10):
            self.wfile.write(last)


async def test_cli_emits_text_before_gateway_finishes():
    SlowStreamGateway.finish.clear()
    with ThreadingHTTPServer(("127.0.0.1", 0), SlowStreamGateway) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        process = await spawn_cli()
        try:
            await bind_and_start(process, f"http://127.0.0.1:{server.server_port}", "test-token")
            delta = json.loads(await asyncio.wait_for(process.stdout.readline(), timeout=5))
            assert delta["kind"] == "message.delta"
            assert delta["payload"]["text"] == "First part"
            SlowStreamGateway.finish.set()
            frames = [
                json.loads(await asyncio.wait_for(process.stdout.readline(), timeout=5))
                for _ in range(2)
            ]
            assert frames[-1]["kind"] == "run.settled"
            assert frames[-1]["payload"]["stop_reason"] == "completed"
            await stop_cli(process)
        finally:
            SlowStreamGateway.finish.set()
            server.shutdown()
            if process.returncode is None:
                process.kill()
                await process.wait()


async def test_cli_settles_for_budget_before_an_unfinishable_tool_round(monkeypatch):
    monkeypatch.setenv("AGENT_MAX_TURNS", "1")
    monkeypatch.setattr(StubGateway, "model_calls", 0)
    server, base = start_stub()
    process = await spawn_cli()
    try:
        await bind_and_start(process, base, "test-token")
        frame = json.loads(await asyncio.wait_for(process.stdout.readline(), timeout=10))
        assert frame["kind"] == "run.settled"
        assert frame["payload"]["stop_reason"] == "budget_exhausted"
        assert frame["payload"]["message"]["text"] == ""
        await stop_cli(process)
    finally:
        server.shutdown()
        if process.returncode is None:
            process.kill()
            await process.wait()


async def test_cli_enforces_contract_id_space():
    process = await spawn_cli()
    try:
        ready = json.loads(await asyncio.wait_for(process.stdout.readline(), timeout=20))
        assert ready["kind"] == "runtime.ready"
        bad = await talk(process, {
            "v": 1, "type": "request", "id": "s-uuid", "method": "runtime.ping", "params": {},
        })
        assert bad["ok"] is False
        assert bad["error"]["code"] == "invalid_id_space"
        good = await talk(process, {
            "v": 1, "type": "request", "id": "s-1", "method": "runtime.ping", "params": {},
        })
        assert good["ok"] is True
        assert good["id"] == "s-1"
        assert good["result"]["pong"] is True
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()



async def test_scheduler_and_gateway_use_contract_id_sequences():
    import re
    from unittest.mock import AsyncMock

    import httpx

    from app.runtime.agent import pipe_gateway, scheduler

    sent = []

    class FakeStdin:
        async def drain(self):
            return None

    class FakeStderr:
        async def readline(self):
            return b""

    class FakeProcess:
        stdin = FakeStdin()
        stderr = FakeStderr()

    cli = scheduler.CliProcess("slot", FakeProcess())
    cli.send = AsyncMock(side_effect=lambda frame: sent.append(frame))
    cli.read_frame = AsyncMock(side_effect=lambda _timeout: {
        "type": "response", "id": sent[-1]["id"], "ok": True, "result": {"pong": True},
    })
    assert await cli.request("runtime.ping", {}, 2) == {"pong": True}
    assert await cli.request("runtime.ping", {}, 2) == {"pong": True}
    assert len(sent) == 2
    assert all(re.fullmatch(r"s-[0-9]+", frame["id"]) for frame in sent)
    assert int(sent[1]["id"].split("-")[1]) == int(sent[0]["id"].split("-")[1]) + 1

    gateway_frames = []

    def send(frame):
        gateway_frames.append(frame)
        queue = transport.replies[frame["id"]]
        queue.put_nowait({"v": 1, "type": "gateway", "id": frame["id"], "status": 200})
        queue.put_nowait({"v": 1, "type": "gateway", "id": frame["id"], "end": True})

    transport = pipe_gateway.Transport(send)
    response = await transport.handle_async_request(httpx.Request(
        "POST", "http://127.0.0.1/internal/agent/checkpoint", content=b"{}",
    ))
    assert response.status_code == 200
    assert pipe_gateway.CID_PATTERN.fullmatch(gateway_frames[0]["id"])
