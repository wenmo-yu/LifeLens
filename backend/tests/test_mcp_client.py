"""MCP stdio client: handshake, calls, and the awkward paths.

The fixture server runs as a plain local process on purpose: this covers the
protocol layer on every platform. Isolation is `mcp_execution`'s job and is
verified separately (ADR 0029/0031).
"""

import asyncio
import sys
from pathlib import Path

import pytest

from app.runtime.agent import mcp_client

SERVER = Path(__file__).parent / "fixtures" / "mcp_stdio_server.py"


async def start_client():
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(SERVER),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    client = mcp_client.StdioMcpClient(process.stdout, process.stdin)
    return process, client


async def stop(process) -> None:
    try:
        if process.returncode is None:
            process.terminate()
        await asyncio.wait_for(process.wait(), timeout=10)
    except (TimeoutError, ProcessLookupError):
        process.kill()


@pytest.mark.asyncio
async def test_initialize_then_list_tools():
    process, client = await start_client()
    try:
        info = await client.initialize(5.0)
        assert info["serverInfo"]["name"] == "fixture-server"
        tools = await client.list_tools(5.0)
        assert {item["name"] for item in tools} == {"echo", "boom", "slow", "big"}
    finally:
        await stop(process)


@pytest.mark.asyncio
async def test_call_tool_returns_text_content():
    process, client = await start_client()
    try:
        await client.initialize(5.0)
        result = await client.call_tool("echo", {"text": "hello mcp"}, 5.0)
        assert result["is_error"] is False
        assert result["content"] == [{"type": "text", "text": "hello mcp"}]
        assert result["dropped"] == 0
    finally:
        await stop(process)


@pytest.mark.asyncio
async def test_tool_error_is_reported_not_raised():
    process, client = await start_client()
    try:
        await client.initialize(5.0)
        result = await client.call_tool("boom", {}, 5.0)
        assert result["is_error"] is True
        assert result["content"][0]["text"] == "boom"
    finally:
        await stop(process)


@pytest.mark.asyncio
async def test_slow_tool_times_out():
    process, client = await start_client()
    try:
        await client.initialize(5.0)
        with pytest.raises(mcp_client.McpTimeout):
            await client.call_tool("slow", {}, 0.5)
    finally:
        await stop(process)


@pytest.mark.asyncio
async def test_oversized_result_is_truncated_and_non_text_dropped():
    process, client = await start_client()
    try:
        await client.initialize(5.0)
        result = await client.call_tool("big", {}, 10.0)
        assert result["truncated"] is True
        assert result["dropped"] >= 1  # the image block
        assert len(result["content"][0]["text"]) == mcp_client.MAX_TEXT_CHARS
        assert all(item["type"] == "text" for item in result["content"])
    finally:
        await stop(process)


@pytest.mark.asyncio
async def test_unknown_tool_surfaces_rpc_error():
    process, client = await start_client()
    try:
        await client.initialize(5.0)
        with pytest.raises(mcp_client.McpProtocolError) as raised:
            await client.call_tool("nope", {}, 5.0)
        assert raised.value.code == "-32601"
    finally:
        await stop(process)


@pytest.mark.asyncio
async def test_closed_server_is_a_protocol_error():
    process, client = await start_client()
    process.terminate()
    await process.wait()
    try:
        with pytest.raises(mcp_client.McpProtocolError) as raised:
            await client.initialize(5.0)
        assert raised.value.code == "closed"
    finally:
        await stop(process)


def test_invalid_frames_are_rejected():
    with pytest.raises(mcp_client.McpProtocolError) as raised:
        mcp_client._decode_line(b'{"id": 1, "result": {}}')
    assert raised.value.code == "invalid_frame"
    with pytest.raises(mcp_client.McpProtocolError):
        mcp_client._decode_line(b"not json")
    with pytest.raises(mcp_client.McpProtocolError) as huge:
        mcp_client._decode_line(b"{" + b"a" * (mcp_client.MAX_FRAME_BYTES + 10) + b"}")
    assert huge.value.code == "frame_too_large"


def test_normalise_result_bounds_content():
    payload = {
        "content": [{"type": "text", "text": "a" * 100} for _ in range(60)],
        "isError": False,
    }
    result = mcp_client.normalise_result(payload)
    assert len(result["content"]) <= mcp_client.MAX_CONTENT_ITEMS
    assert result["dropped"] >= 10
