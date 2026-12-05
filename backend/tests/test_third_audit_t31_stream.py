"""Third audit B302/Z04: in-flight personal-source revocation stops a slow stream."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import agent_internal as internal


class _FakeFactory:
    def __call__(self):
        @asynccontextmanager
        async def _session():
            yield object()
        return _session()


@pytest.mark.asyncio
async def test_personal_revocation_terminates_live_stream(monkeypatch):
    """The watcher must observe source changes after the model call has started."""
    run = SimpleNamespace(
        payload={"personal_selection": {"record_ids": ["r1"]}},
        user_id="owner",
    )

    async def fake_capability(watch, token):
        return SimpleNamespace(run_id="run-1"), run, None, "default"

    monkeypatch.setattr(internal, "_capability", fake_capability)

    async def fake_current(watch, active_run):
        # Simulate the user changing the source after streaming began.
        return False

    monkeypatch.setattr(internal, "_current_personal_selection", fake_current)

    async def slow_source():
        for index in range(40):
            yield {"type": "delta", "text": "private " + str(index)}
            await asyncio.sleep(0.1)

    emitted = []
    with pytest.raises(HTTPException) as exc:
        async for event in internal._guarded_stream(
            slow_source(), _FakeFactory(), "cap-token", run_id="run-1",
        ):
            emitted.append(event)
    assert exc.value.status_code == 409
    assert len(emitted) < 40  # stopped before the slow provider finished


@pytest.mark.asyncio
async def test_ordinary_stream_ignores_source_check(monkeypatch):
    """No selection -> watcher never reads personal authorization."""
    run = SimpleNamespace(payload={}, user_id="owner")

    async def fake_capability(watch, token):
        return SimpleNamespace(run_id="run-2"), run, None, "default"

    monkeypatch.setattr(internal, "_capability", fake_capability)

    async def should_not_run(*_args):
        raise AssertionError("personal check must not run without a selection")

    monkeypatch.setattr(internal, "_current_personal_selection", should_not_run)

    async def short_source():
        yield {"type": "done"}

    events = [
        event async for event in internal._guarded_stream(
            short_source(), _FakeFactory(), "cap-token", run_id="run-2",
        )
    ]
    assert events == [{"type": "done"}]
