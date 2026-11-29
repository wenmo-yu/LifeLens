"""A tiny MCP stdio server used by the client tests.

Speaks newline-delimited JSON-RPC 2.0 and implements just enough of the spec:
``initialize``, ``tools/list`` and ``tools/call``. The tools it exposes are
deliberately awkward — error, slow, oversized — so the client's handling of those
paths is exercised without a real MCP server.
"""

from __future__ import annotations

import json
import sys
import time

TOOLS = [
    {"name": "echo", "description": "echo text back", "inputSchema": {"type": "object"}},
    {"name": "boom", "description": "report an error", "inputSchema": {"type": "object"}},
    {"name": "slow", "description": "answer after five seconds", "inputSchema": {"type": "object"}},
    {"name": "big", "description": "return a large text block", "inputSchema": {"type": "object"}},
]


def reply(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(message: dict) -> None:
    method = message.get("method")
    request_id = message.get("id")
    if method is None:
        return  # notification
    if method == "initialize":
        reply(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "fixture-server", "version": "0.0.1"},
                },
            }
        )
        return
    if method == "tools/list":
        reply({"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}})
        return
    if method == "tools/call":
        params = message.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if name == "echo":
            reply(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [{"type": "text", "text": str(arguments.get("text", ""))}],
                        "isError": False,
                    },
                }
            )
        elif name == "boom":
            reply(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [{"type": "text", "text": "boom"}],
                        "isError": True,
                    },
                }
            )
        elif name == "slow":
            time.sleep(5)
            reply(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"content": [{"type": "text", "text": "late"}], "isError": False},
                }
            )
        elif name == "big":
            reply(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [
                            {"type": "text", "text": "x" * 50_000},
                            {"type": "image", "data": "AAAA", "mimeType": "image/png"},
                        ],
                        "isError": False,
                    },
                }
            )
        else:
            reply(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32601, "message": "unknown tool"},
                }
            )
        return
    reply(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": "method not found"},
        }
    )


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            reply({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse"}})
            continue
        handle(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
