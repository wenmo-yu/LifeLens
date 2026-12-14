"""S8 R2: multi-session authorised jobs, shared budget and coverage receipts."""

from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.services import chat_analysis
from app.services import personal_decision_model as gateway

ROOT = "/api/v1/personal"
CSV = (
    "conversation_id,title,kind,message_id,sender_id,occurred_at,message_type,text\n"
    "a,会话甲,direct,a1,self,2026-06-20T09:00:00+08:00,text,我更喜欢上午整理结构。\n"
    "a,会话甲,direct,a2,self,2026-06-20T09:05:00+08:00,text,我先弄清模块职责再读实现。\n"
    "a,会话甲,direct,a3,self,2026-06-20T09:07:00+08:00,text,我更喜欢上午整理结构。\n"
    "b,会话乙,direct,b1,self,2026-06-21T09:00:00+08:00,text,我对天文摄影很感兴趣。\n"
)

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def private_workspace(monkeypatch):
    with monkeypatch.context() as env:
        for key, value in {
            "AUTH_MODE": "required",
            "PERSONAL_WORKSPACE_ENABLED": "true",
            "AUTH_TOKEN_PEPPER": "s8-r2-fixture-pepper",
            "AUTH_REGISTRATION_SECRET": "fixture-only",
            "AUTH_REGISTRATION_ENABLED": "true",
            "AI_PROVIDER": "local",
            "AI_BASE_URL": "http://127.0.0.1:9/v1",
            "AI_MODEL": "synthetic-fixture",
        }.items():
            env.setenv(key, value)
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


@pytest.fixture
def executor(client):
    from contextlib import asynccontextmanager

    from app.core.database import get_session
    from app.main import app

    class Factory:
        @asynccontextmanager
        async def begin(self):
            async with asynccontextmanager(app.dependency_overrides[get_session])() as db:
                async with db.begin():
                    yield db

    return Factory()


async def owner(client):
    response = await client.post(
        "/api/v1/auth/register",
        headers={
            "X-Registration-Secret": "fixture-only",
        },
        json={"user_id": "s8-r2-owner", "name": "S8 R2"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


async def import_sessions(client, auth):
    scanned = await client.post(
        ROOT + "/conversations/scan",
        headers=auth,
        data={"account": "多会话", "time_zone": "Asia/Shanghai"},
        files={"files": ("chat.csv", CSV.encode(), "text/csv")},
    )
    assert scanned.status_code == 200, scanned.text
    scan = scanned.json()["id"]
    listed = await client.get(f"{ROOT}/conversations/scans/{scan}/sessions", headers=auth)
    sessions = listed.json()["items"]
    selection = {
        "scan_id": scan,
        "sessions": [item["key"] for item in sessions],
        "selves": {item["key"]: "self" for item in sessions},
        "include_undated": False,
    }
    preview = await client.post(ROOT + "/conversations/preview", headers=auth, json=selection)
    assert preview.status_code == 200, preview.text
    saved = await client.post(
        ROOT + "/conversations/imports",
        headers=auth,
        json={
            "selection": selection,
            "fingerprint": preview.json()["fingerprint"],
            "request_key": str(uuid4()),
        },
    )
    assert saved.status_code == 201, saved.text
    return [item["id"] for item in (await client.get(ROOT + "/conversations", headers=auth)).json()]


class Provider:
    def __init__(self, output=None):
        self.output = output or {"candidates": []}

    async def generate_json_with_usage(self, *, before_dispatch, **kwargs):
        await before_dispatch()
        return self.output, {"input_tokens": 40, "output_tokens": 20}


async def test_multi_session_job_has_one_authorisation_and_shared_budget(
    client, executor, monkeypatch
):
    auth = await owner(client)
    sessions = await import_sessions(client, auth)
    selection = {
        "session_ids": sessions,
        "time_zone": "Asia/Shanghai",
        "budget": 20_000,
        "include_undated": False,
        # The adapter now forwards the real mode and coverage keys include it,
        # so a covered unit is only skipped under the SAME mode.
        "mode": "incremental",
    }
    preview = await client.post(ROOT + "/analysis/jobs/preview", headers=auth, json=selection)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert len(body["sessions"]) == 2 and body["selected"] == 4
    started = await client.post(
        ROOT + "/analysis/jobs",
        headers=auth,
        json={
            "selection": selection,
            "fingerprint": body["fingerprint"],
            "request_key": str(uuid4()),
            "confirmed": True,
        },
    )
    assert started.status_code == 201, started.text
    job = started.json()
    assert job["status"] in ("queued", "running")
    children = await client.get(f"{ROOT}/analysis/jobs/{job['id']}/sessions", headers=auth)
    assert children.status_code == 200, children.text
    assert len(children.json()["items"]) == 2
    assert sum(item["allocation"] for item in children.json()["items"]) <= selection["budget"]
    paused = await client.post(f"{ROOT}/analysis/jobs/{job['id']}/pause", headers=auth)
    assert paused.status_code == 200, paused.text
    runs = (await client.get(ROOT + "/analysis/runs", headers=auth)).json()
    assert len(runs) == 2 and {item["status"] for item in runs} == {"paused"}


async def test_incremental_preview_skips_covered_messages(client, executor, monkeypatch):
    auth = await owner(client)
    sessions = await import_sessions(client, auth)
    monkeypatch.setattr(gateway, "_provider", lambda _: Provider())
    selection = {
        "session_ids": sessions,
        "time_zone": "Asia/Shanghai",
        "budget": 20_000,
        "include_undated": False,
        # Coverage keys include the mode, and the adapter now forwards the real
        # mode, so a covered unit is only skipped under the SAME mode.
        "mode": "incremental",
    }
    preview = await client.post(ROOT + "/analysis/jobs/preview", headers=auth, json=selection)
    started = await client.post(
        ROOT + "/analysis/jobs",
        headers=auth,
        json={
            "selection": selection,
            "fingerprint": preview.json()["fingerprint"],
            "request_key": str(uuid4()),
            "confirmed": True,
        },
    )
    assert started.status_code == 201, started.text
    while await chat_analysis.process_one(executor):
        pass
    selection["mode"] = "incremental"
    again = await client.post(ROOT + "/analysis/jobs/preview", headers=auth, json=selection)
    assert again.status_code == 200, again.text
    assert again.json()["selected"] == 0
    receipt = await client.get(ROOT + "/analysis/coverage", headers=auth)
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["total"] == 4
    assert all(item["status"] == "no_candidate" for item in receipt.json()["items"])


async def test_run_insight_links_and_revision_on_new_evidence(client, executor, monkeypatch):
    auth = await owner(client)
    sessions = await import_sessions(client, auth)
    target_session = None
    for session in sessions:
        rows = (await client.get(f"{ROOT}/conversations/{session}/messages", headers=auth)).json()[
            "items"
        ]
        if any("上午整理结构" in row["text"] for row in rows):
            target_session = session
            break
    assert target_session

    class FirstProvider:
        def __init__(self):
            self.count = 0

        async def generate_json_with_usage(self, *, before_dispatch, messages, **kwargs):
            await before_dispatch()
            self.count += 1
            sources = [
                item
                for item in __import__("json").loads(messages[1]["content"])
                if "上午整理结构" in item["text"]
            ]
            return (
                {
                    "candidates": [
                        {"kind": "preference", "message_id": item["id"], "quote": item["text"]}
                        for item in sources[:1]
                    ]
                },
                {"input_tokens": 40, "output_tokens": 20},
            )

    provider = FirstProvider()
    monkeypatch.setattr(gateway, "_provider", lambda _: provider)
    selection = {
        "session_ids": [target_session],
        "time_zone": "Asia/Shanghai",
        "budget": 20_000,
        "include_undated": False,
        "mode": "full",
    }
    preview = await client.post(ROOT + "/analysis/jobs/preview", headers=auth, json=selection)
    for _ in range(2):
        started = await client.post(
            ROOT + "/analysis/jobs",
            headers=auth,
            json={
                "selection": selection,
                "fingerprint": preview.json()["fingerprint"],
                "request_key": str(uuid4()),
                "confirmed": True,
            },
        )
        assert started.status_code == 201, started.text
        while await chat_analysis.process_one(executor):
            pass
    insights = (await client.get(ROOT + "/insights", headers=auth)).json()
    assert len(insights) == 1 and insights[0]["evidence_count"] == 1
    receipt = await client.get(ROOT + "/analysis/run-insights", headers=auth)
    assert receipt.status_code == 200, receipt.text
    links = receipt.json()
    assert len(links["items"]) == 2
    effects = {item["effect"] for item in links["items"]}
    assert any(effect in ("created", "evidence_added") for effect in effects)
    assert "reused" in effects
