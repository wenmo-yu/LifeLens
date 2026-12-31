import uuid

import pytest

from app.core.config import get_settings

BASE = "/api/v1/personal/sample-workspace"
RECORDS = "/api/v1/personal/records"
CLAIMS = "/api/v1/personal/profile/claims"
GOALS = "/api/v1/personal/goals"
WEEKS = "/api/v1/personal/weeks"
REVIEWS = "/api/v1/personal/reviews"


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "sample-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-sample-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def register(client, user_id: str):
    result = await client.post(
        "/api/v1/auth/register",
        json={"user_id": user_id, "name": "sample test owner"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


async def test_sample_workspace_loads_then_clears_cleanly(client, private_desktop):
    user = f"sample-{uuid.uuid4().hex[:8]}"
    headers = await register(client, user)

    status = await client.get(BASE, headers=headers)
    assert status.status_code == 200, status.text
    assert status.json() == {
        "loaded": False, "eligible": True, "week_start": None, "counts": None,
    }

    loaded = await client.post(BASE, headers=headers)
    assert loaded.status_code == 200, loaded.text
    body = loaded.json()
    assert body["loaded"] is True and body["eligible"] is False
    assert body["counts"] == {
        "records": 3, "claims": 2, "goals": 1, "actions": 3, "reviews": 1,
    }
    week_start = body["week_start"]

    records = (await client.get(RECORDS, headers=headers)).json()
    assert len(records) == 3
    assert all(item["source_note"] == "示例工作区" for item in records)
    assert all(item["body"].startswith("【示例】") for item in records)

    claims = (await client.get(CLAIMS, headers=headers)).json()
    assert len(claims) == 2
    assert all(item["approval_status"] == "confirmed" for item in claims)
    record_ids = {str(item["id"]) for item in records}
    for claim in claims:
        assert claim["source_refs"]
        assert all(
            ref.startswith("record:") and ref.split(":")[1] in record_ids
            for ref in claim["source_refs"]
        )

    goals = (await client.get(GOALS, headers=headers)).json()
    assert len(goals) == 1 and goals[0]["title"].startswith("【示例】")

    week = (await client.get(f"{WEEKS}/{week_start}", headers=headers)).json()
    assert week["capacity_minutes"] == 360
    assert len(week["actions"]) == 3
    assert all(action["title"].startswith("【示例】") for action in week["actions"])
    assert week["spent_minutes"] == 75
    assert week["source_record"]["id"] in record_ids
    assert len(week.get("history", [])) == 1

    reviews = (await client.get(REVIEWS, headers=headers)).json()
    assert len(reviews) == 1 and reviews[0]["status"] == "confirmed"

    # Loading again is idempotent and does not duplicate anything.
    again = await client.post(BASE, headers=headers)
    assert again.status_code == 200
    assert len((await client.get(RECORDS, headers=headers)).json()) == 3

    cleared = await client.delete(BASE, headers=headers)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json() == {
        "cleared": True,
        "removed": {"records": 3, "claims": 2, "goals": 1, "weeks": 1, "reviews": 1},
    }

    assert (await client.get(RECORDS, headers=headers)).json() == []
    assert (await client.get(CLAIMS, headers=headers)).json() == []
    assert (await client.get(GOALS, headers=headers)).json() == []
    assert (await client.get(REVIEWS, headers=headers)).json() == []
    cleared_week = await client.get(f"{WEEKS}/{week_start}", headers=headers)
    assert cleared_week.status_code == 200
    assert cleared_week.json()["capacity_minutes"] is None
    assert cleared_week.json()["actions"] == []

    final = await client.get(BASE, headers=headers)
    assert final.json()["loaded"] is False
    assert final.json()["eligible"] is True

    # Clearing an already-clear workspace is a no-op.
    noop = await client.delete(BASE, headers=headers)
    assert noop.json() == {"cleared": False, "removed": {}}

    # Loading again after clearing works end to end.
    reloaded = await client.post(BASE, headers=headers)
    assert reloaded.status_code == 200
    assert reloaded.json()["counts"]["records"] == 3


async def test_sample_workspace_keeps_real_records_and_rejects_other_content(
    client, private_desktop,
):
    user = f"sample-{uuid.uuid4().hex[:8]}"
    headers = await register(client, user)

    real = await client.post(
        RECORDS,
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        json={"body": "真实记录：今天完成了复盘。", "event_date": None},
    )
    assert real.status_code == 201, real.text
    real_id = real.json()["id"]

    # A first real record must not lock the sample out: onboarding asks the user
    # to write one before offering the sample workspace.
    status = await client.get(BASE, headers=headers)
    assert status.status_code == 200
    assert status.json()["eligible"] is True

    loaded = await client.post(BASE, headers=headers)
    assert loaded.status_code == 200, loaded.text
    assert loaded.json()["counts"]["records"] == 3

    records = (await client.get(RECORDS, headers=headers)).json()
    assert len(records) == 4

    # A new real record written next to the sample survives clearing.
    added = await client.post(
        RECORDS,
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        json={"body": "载入示例后写下的真实记录。", "event_date": None},
    )
    assert added.status_code == 201, added.text
    added_id = added.json()["id"]

    cleared = await client.delete(BASE, headers=headers)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["removed"] == {
        "records": 3, "claims": 2, "goals": 1, "weeks": 1, "reviews": 1,
    }

    remaining = (await client.get(RECORDS, headers=headers)).json()
    assert {item["id"] for item in remaining} == {real_id, added_id}

    # After clearing, the sample is offered again because only records remain.
    restored = await client.get(BASE, headers=headers)
    assert restored.json()["loaded"] is False
    assert restored.json()["eligible"] is True

    # Other workspace content still blocks the sample to keep clearing safe.
    goal = await client.post(
        GOALS,
        headers=headers,
        json={
            "request_key": str(uuid.uuid4()),
            "title": "真实目标",
            "domain": "growth",
            "priority": 2,
            "success_criteria": "完成第一版",
            "target_date": None,
            "status": "active",
        },
    )
    assert goal.status_code in (200, 201), goal.text

    blocked = await client.post(BASE, headers=headers)
    assert blocked.status_code == 409
    assert "只有个人记录" in blocked.json()["detail"]


async def test_clearing_sample_keeps_actions_the_user_added(client, private_desktop):
    user = f"sample-{uuid.uuid4().hex[:8]}"
    headers = await register(client, user)

    loaded = await client.post(BASE, headers=headers)
    assert loaded.status_code == 200, loaded.text
    week_start = loaded.json()["week_start"]
    week = (await client.get(f"{WEEKS}/{week_start}", headers=headers)).json()
    existing = [
        {"id": action["id"], "title": action["title"], "planned_minutes": action["planned_minutes"]}
        for action in week["actions"]
    ]
    planned = await client.put(
        f"{WEEKS}/{week_start}/plan",
        headers=headers,
        json={
            "revision": week["revision"],
            "actions": existing + [
                {"title": "我自己加的行动", "planned_minutes": 20},
            ],
        },
    )
    assert planned.status_code == 200, planned.text
    planned_week = planned.json()
    own_id = next(
        action["id"] for action in planned_week["actions"]
        if action["title"] == "我自己加的行动"
    )
    today = planned_week["week_start"]
    logged = await client.post(
        f"{WEEKS}/{week_start}/actual",
        headers=headers,
        json={
            "revision": planned_week["revision"],
            "request_key": str(uuid.uuid4()),
            "action_id": own_id,
            "occurred_on": today,
            "actual_minutes": 10,
            "outcome": "我自己的投入",
            "completed": False,
        },
    )
    assert logged.status_code == 200, logged.text

    cleared = await client.delete(BASE, headers=headers)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["removed"] == {
        "records": 3, "claims": 2, "goals": 1, "weeks": 0, "reviews": 1,
    }

    kept = (await client.get(f"{WEEKS}/{week_start}", headers=headers)).json()
    assert [action["title"] for action in kept["actions"]] == ["我自己加的行动"]
    assert kept["spent_minutes"] == 10
    assert kept["goal"] != "【示例】这周三晚把手机留在客厅再睡觉"
    assert kept["source_record"] is None
    assert (await client.get(RECORDS, headers=headers)).json() == []
    assert (await client.get(CLAIMS, headers=headers)).json() == []
    assert (await client.get(GOALS, headers=headers)).json() == []
    assert (await client.get(REVIEWS, headers=headers)).json() == []
