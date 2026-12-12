"""S8 R1 regressions: pasted identity, date defaults and persistent import jobs."""

from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.ingestion.conversations import archive
from app.services import chat_archive as chats

ROOT = "/api/v1/personal"
PASTE = (
    "没有时间的补充说明\n"
    "[2026-06-20 09:01] 我: 我更喜欢上午处理复杂的事情。\n"
    "[2026-06-20 10:02] 同事: 我更喜欢夜间处理复杂的事情。\n"
)

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def private_workspace(monkeypatch):
    with monkeypatch.context() as env:
        for key, value in {
            "AUTH_MODE": "required",
            "PERSONAL_WORKSPACE_ENABLED": "true",
            "AUTH_TOKEN_PEPPER": "s8-r1-fixture-pepper",
            "AUTH_REGISTRATION_SECRET": "fixture-only",
            "AUTH_REGISTRATION_ENABLED": "true",
            "AI_PROVIDER": "local",
            "AI_BASE_URL": "http://127.0.0.1:9/v1",
            "AI_MODEL": "synthetic-fixture",
        }.items():
            env.setenv(key, value)
        get_settings.cache_clear()
        chats.SCANS.clear()
        yield
        chats.SCANS.clear()
    get_settings.cache_clear()


async def owner(client, user_id="s8-r1-owner"):
    result = await client.post("/api/v1/auth/register", headers={
        "X-Registration-Secret": "fixture-only",
    }, json={"user_id": user_id, "name": "S8 R1"})
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


async def test_pasted_labels_become_local_sender_candidates():
    import io
    from zoneinfo import ZoneInfo

    sessions = archive.parse("paste.txt", io.BytesIO(PASTE.encode()), ZoneInfo("Asia/Shanghai"))
    assert len(sessions) == 1
    senders = set(sessions[0].participants)
    assert len(senders) == 2
    assert all(sender.startswith("local:") for sender in senders)
    assert any(row.sender is None for row in sessions[0].messages)


async def test_pasted_identity_can_be_confirmed_for_analysis(client):
    auth = await owner(client)
    scanned = await client.post(ROOT + "/conversations/scan", headers=auth,
        data={"account": "粘贴", "time_zone": "Asia/Shanghai"},
        files={"files": ("paste.txt", PASTE.encode(), "text/plain")})
    assert scanned.status_code == 200, scanned.text
    scan = scanned.json()["id"]
    sessions = await client.get(f"{ROOT}/conversations/scans/{scan}/sessions", headers=auth)
    participants = sessions.json()["items"][0]["participants"]
    self_sender = next(item["id"] for item in participants if "local:" in item["id"])
    selection = {
        "scan_id": scan, "sessions": [sessions.json()["items"][0]["key"]],
        "selves": {sessions.json()["items"][0]["key"]: self_sender},
        "since": "2026-06-20", "until": "2026-06-20", "include_undated": False,
    }
    preview = await client.post(ROOT + "/conversations/preview", headers=auth, json=selection)
    assert preview.status_code == 200, preview.text
    assert preview.json()["selected"] == 2
    assert preview.json()["undated"] == 0
    selection["include_undated"] = True
    included = await client.post(ROOT + "/conversations/preview", headers=auth, json=selection)
    assert included.json()["selected"] == 3 and included.json()["undated"] == 1
    committed = await client.post(ROOT + "/conversations/imports", headers=auth, json={
        "selection": selection, "fingerprint": included.json()["fingerprint"],
        "request_key": str(uuid4()),
    })
    assert committed.status_code == 201, committed.text
    conversation = (await client.get(ROOT + "/conversations", headers=auth)).json()[0]
    assert conversation["self_confirmed"] is True
    messages = (await client.get(
        f"{ROOT}/conversations/{conversation['id']}/messages", headers=auth)).json()["items"]
    assert sum(item["self"] for item in messages) == 1


async def test_import_job_persists_staging_and_reply_metadata(client):
    auth = await owner(client)
    csv = (
        "conversation_id,title,kind,message_id,sender_id,occurred_at,message_type,text,reply_to\n"
        "c1,访谈,direct,m1,self,2026-06-20T09:00:00+08:00,text,先看整体结构,\n"
        "c1,访谈,direct,m2,self,2026-06-20T09:05:00+08:00,reply,再补充一点,m1\n"
    )
    created = await client.post(ROOT + "/conversations/import-jobs", headers=auth,
        data={"account": "任务导入", "time_zone": "Asia/Shanghai", "request_key": str(uuid4())},
        files={"files": ("chat.csv", csv.encode(), "text/csv")})
    assert created.status_code == 201, created.text
    job = created.json()
    assert job["status"] in ("ready_for_review", "completed")
    detail = await client.get(f"{ROOT}/conversations/import-jobs/{job['id']}", headers=auth)
    assert detail.status_code == 200, detail.text
    assert detail.json()["message_count"] == 2
    staged = await client.get(f"{ROOT}/conversations/import-jobs/{job['id']}/items", headers=auth)
    assert staged.status_code == 200, staged.text
    rows = staged.json()["items"]
    assert rows[1]["reply_to"] == "m1"


async def test_scan_quota_is_per_owner(client):
    auth = await owner(client)
    other = await owner(client, "s8-r1-other")
    payload = PASTE.encode()
    for index in range(2):
        result = await client.post(ROOT + "/conversations/scan", headers=auth,
            data={"account": f"a{index}", "time_zone": "Asia/Shanghai"},
            files={"files": ("paste.txt", payload, "text/plain")})
        assert result.status_code == 200, result.text
    rejected = await client.post(ROOT + "/conversations/scan", headers=auth,
        data={"account": "a2", "time_zone": "Asia/Shanghai"},
        files={"files": ("paste.txt", payload, "text/plain")})
    assert rejected.status_code == 429, rejected.text
    allowed = await client.post(ROOT + "/conversations/scan", headers=other,
        data={"account": "b", "time_zone": "Asia/Shanghai"},
        files={"files": ("paste.txt", payload, "text/plain")})
    assert allowed.status_code == 200, allowed.text
