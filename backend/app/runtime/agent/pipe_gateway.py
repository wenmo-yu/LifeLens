"""Relay only the three internal Agent operations over the inherited CLI pipes."""

import asyncio
import itertools
import json
import re
from collections.abc import Callable

import httpx

# Runtime JSONL v1: scheduler->CLI uses s-<n>, CLI->scheduler uses c-<n>.
_GATEWAY_REQUEST_SEQ = itertools.count(1)
CID_PATTERN = re.compile(r"^c-[0-9]+$")

PATHS = frozenset({
    "/internal/agent/model/complete",
    "/internal/agent/tools/invoke",
    "/internal/agent/checkpoint",
})


class _Reply(httpx.AsyncByteStream):
    def __init__(self, read, close):
        self.read = read
        self.close = close

    async def __aiter__(self):
        while True:
            frame = await self.read()
            if frame.get("end"):
                return
            if "line" not in frame:
                raise httpx.RemoteProtocolError("Invalid gateway reply")
            yield frame["line"].encode("utf-8")

    async def aclose(self):
        self.close()


class Transport(httpx.AsyncBaseTransport):
    def __init__(self, send: Callable[[dict], None]):
        self.send = send
        self.replies: dict[str, asyncio.Queue] = {}

    async def receive(self, frame: dict) -> None:
        if queue := self.replies.get(frame.get("id")):
            await queue.put(frame)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST" or request.url.path not in PATHS or self.replies:
            raise httpx.RequestError("Invalid or overlapping gateway request")
        request_id = f"c-{next(_GATEWAY_REQUEST_SEQ)}"
        queue: asyncio.Queue = asyncio.Queue(maxsize=32)
        self.replies[request_id] = queue

        def close() -> None:
            self.replies.pop(request_id, None)
            # Unblock a queued receive when the request was cancelled.
            if queue.full():
                queue.get_nowait()

        async def read() -> dict:
            try:
                return await asyncio.wait_for(queue.get(), timeout=120)
            except TimeoutError as exc:
                raise httpx.ReadTimeout("Gateway relay timed out") from exc

        try:
            self.send({
                "v": 1, "type": "request", "id": request_id, "method": "gateway.request",
                "params": {"path": request.url.path, "body": json.loads(await request.aread())},
            })
            first = await read()
            return httpx.Response(first["status"], stream=_Reply(read, close))
        except BaseException:
            close()
            raise


async def relay(frame: dict, *, send, api_base: str, token: str, timeout: float) -> None:
    request_id = frame.get("id")
    params = frame.get("params")
    if (
        not isinstance(request_id, str)
        or not CID_PATTERN.fullmatch(request_id)
        or len(request_id) > 64
    ):
        raise RuntimeError("Invalid gateway request ID")
    if not isinstance(params, dict):
        raise RuntimeError("Invalid gateway request")
    path, body = params.get("path"), params.get("body")
    if not isinstance(path, str) or path not in PATHS or not isinstance(body, dict):
        raise RuntimeError("Gateway operation is not allowed")
    envelope = {"v": 1, "type": "gateway", "id": request_id}
    started = False
    try:
        async with httpx.AsyncClient(
            base_url=api_base,
            headers={"X-Agent-Capability": token, "Accept-Encoding": "identity"},
            timeout=timeout, trust_env=False,
        ) as client:
            async with client.stream("POST", path, json=body) as response:
                await send({**envelope, "status": response.status_code})
                started = True
                if response.is_success:
                    async for line in response.aiter_lines():
                        if len(line.encode("utf-8")) > 200_000:
                            raise RuntimeError("Gateway response line exceeds the relay limit")
                        await send({**envelope, "line": line + "\n"})
    except httpx.RequestError as exc:
        if started:
            raise RuntimeError("Gateway stream interrupted") from exc
        await send({**envelope, "status": 503})
    await send({**envelope, "end": True})
