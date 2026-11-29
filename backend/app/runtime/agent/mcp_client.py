"""Minimal MCP stdio client: JSON-RPC 2.0 over newline-delimited JSON.

Scope: the three calls the gateway needs (`initialize`, `tools/list`,
`tools/call`). No sampling, no roots, no server-initiated requests — those arrive
as notifications and are ignored, which keeps the client's attack surface small.

Isolation is **not** this module's job: it only speaks to a process that
`mcp_execution` already started inside the AppContainer.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

PROTOCOL_VERSION = "2025-06-18"
MAX_FRAME_BYTES = 65536
MAX_TEXT_CHARS = 20_000
MAX_CONTENT_ITEMS = 50


class McpProtocolError(Exception):
    """The peer violated the framing or JSON-RPC contract."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class McpTimeout(TimeoutError):
    """The peer did not answer within the deadline."""


def _decode_line(line: bytes) -> dict:
    if len(line) > MAX_FRAME_BYTES:
        raise McpProtocolError("frame_too_large", f"{len(line)} bytes")
    try:
        message = json.loads(line.decode("utf-8", "strict"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise McpProtocolError("invalid_json", type(exc).__name__) from exc
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        raise McpProtocolError("invalid_frame", "not a JSON-RPC 2.0 object")
    return message


def normalise_result(result: dict) -> dict:
    """Keep text content, drop everything else, and bound the total size.

    Non-text blocks (images, audio, resource links) are counted but not returned:
    the gateway only renders text, and silently forwarding megabytes of base64
    into the model context is exactly the failure this boundary should prevent.
    """

    content = result.get("content") if isinstance(result, dict) else None
    items: list[dict] = []
    dropped = 0
    total = 0
    for item in content or []:
        if len(items) >= MAX_CONTENT_ITEMS:
            dropped += 1
            continue
        if not isinstance(item, dict) or item.get("type") != "text":
            dropped += 1
            continue
        text = str(item.get("text", ""))
        remaining = MAX_TEXT_CHARS - total
        if remaining <= 0:
            dropped += 1
            continue
        items.append({"type": "text", "text": text[:remaining]})
        total += min(len(text), remaining)
    return {
        "content": items,
        "is_error": bool(result.get("isError")) if isinstance(result, dict) else False,
        "dropped": dropped,
        "truncated": total >= MAX_TEXT_CHARS,
    }


class StdioMcpClient:
    """One request/response channel over an already-started process."""

    def __init__(self, reader: asyncio.StreamReader, writer, *, name: str = "careerlens-agent"):
        self._reader = reader
        self._writer = writer
        self._name = name
        self._next_id = 0
        self.closed = False

    async def _send(self, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(body) > MAX_FRAME_BYTES:
            raise McpProtocolError("frame_too_large", f"outbound {len(body)} bytes")
        try:
            self._writer.write(body + b"\n")
            await self._writer.drain()
        except (ProcessLookupError, ConnectionResetError, BrokenPipeError, RuntimeError) as exc:
            # The server died before we could write; report it as a closed channel
            # rather than leaking an asyncio-internal exception to callers.
            raise McpProtocolError("closed", "server stdin is gone") from exc

    async def _read(self, timeout: float) -> dict:
        try:
            line = await asyncio.wait_for(self._reader.readline(), timeout)
        except TimeoutError as exc:
            raise McpTimeout(f"no response within {timeout}s") from exc
        except (asyncio.LimitOverrunError, ValueError) as exc:
            raise McpProtocolError("frame_too_large", "readline limit exceeded") from exc
        if not line:
            raise McpProtocolError("closed", "server closed stdout")
        return _decode_line(line)

    async def request(self, method: str, params: dict, timeout: float) -> Any:
        self._next_id += 1
        request_id = self._next_id
        await self._send(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise McpTimeout(f"{method} timed out after {timeout}s")
            message = await self._read(remaining)
            if message.get("id") != request_id:
                # Notifications and server-initiated requests are not answered.
                continue
            error = message.get("error")
            if error:
                code = str((error or {}).get("code", "rpc_error"))
                raise McpProtocolError(code, str((error or {}).get("message", ""))[:200])
            return message.get("result")

    async def initialize(self, timeout: float) -> dict:
        result = await self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": self._name, "version": "0.4.0"},
            },
            timeout,
        )
        await self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        if not isinstance(result, dict):
            raise McpProtocolError("invalid_result", "initialize returned no object")
        return result

    async def list_tools(self, timeout: float) -> list[dict]:
        result = await self.request("tools/list", {}, timeout)
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise McpProtocolError("invalid_result", "tools/list returned no array")
        return [item for item in tools if isinstance(item, dict) and "name" in item]

    async def call_tool(self, name: str, arguments: dict, timeout: float) -> dict:
        result = await self.request(
            "tools/call", {"name": name, "arguments": arguments or {}}, timeout
        )
        if not isinstance(result, dict):
            raise McpProtocolError("invalid_result", "tools/call returned no object")
        return normalise_result(result)
