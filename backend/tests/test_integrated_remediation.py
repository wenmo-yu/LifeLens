"""第一轮整体整改的组合回归：资源账本、行动身份与计划生命周期。"""

import uuid
from datetime import date, timedelta

import pytest

from app.core.config import get_settings

WEEK = date(2026, 12, 7)
GOALS = "/api/v1/personal/goals"
PLANS = "/api/v1/personal/plans"


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "remediation-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-remediation-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


def key():
    return str(uuid.uuid4())


async def register(client, user_id):
    result = await client.post(
        "/api/v1/auth/register",
        json={"user_id": user_id, "name": "remediation owner"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


async def new_goal(client, headers, title):
    response = await client.post(
        GOALS,
        headers=headers,
        json={
            "request_key": key(),
            "title": title,
            "domain": "personal",
            "priority": 1,
            "success_criteria": "完成可展示成果",
            "target_date": (WEEK + timedelta(days=30)).isoformat(),
            "status": "active",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def capacity(client, headers, minutes):
    response = await client.put(
        f"/api/v1/personal/weeks/{WEEK}/capacity",
        headers=headers,
        json={
            "revision": 0,
            "time_zone": "Asia/Shanghai",
            "capacity_minutes": minutes,
            "goal": "本周兼顾计划",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def draft(
    client, headers, goal, *, request_key=None, action_id=None, minutes=480, replaces=None
):
    response = await client.post(
        PLANS,
        headers=headers,
        json={
            "request_key": request_key or key(),
            "week_start": WEEK.isoformat(),
            "goal_ids": [goal["id"]],
            "actions": [
                {
                    "id": action_id,
                    "title": "实践行动",
                    "goal_ids": [goal["id"]],
                    "planned_minutes": minutes,
                    "depends_on": [],
                    "origin": "manual",
                }
            ],
            "revisions": {
                "capacity_revision": 1,
                "ledger_revision": 0,
                "goal_revisions": {goal["id"]: goal["revision"]},
            },
            "replaces": replaces or [],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def activate_body(plan, ledger_revision):
    return {
        "plan_id": plan["id"],
        "revision": plan["revision"],
        "revisions": {
            "capacity_revision": 1,
            "ledger_revision": ledger_revision,
            "goal_revisions": {
                goal_id: plan["input_revision_set"]["goal_revisions"][goal_id]
                for goal_id in plan["goal_ids"]
            },
        },
        "replaces": [],
    }


async def progress(
    client, headers, plan, action_id, minutes, *, ledger_revision=1, request_key=None
):
    response = await client.post(
        f"{PLANS}/{plan['id']}/progress",
        headers=headers,
        json={
            "plan_id": plan["id"],
            "revision": plan["revision"],
            "request_key": request_key or key(),
            "action_id": action_id,
            "occurred_on": WEEK.isoformat(),
            "actual_minutes": minutes,
            "outcome": "真实投入",
            "completed": False,
            "revisions": {
                "capacity_revision": 1,
                "ledger_revision": ledger_revision,
                "goal_revisions": {},
            },
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def status_change(client, headers, plan, status, ledger_revision):
    response = await client.post(
        f"{PLANS}/{plan['id']}/status",
        headers=headers,
        json={
            "plan_id": plan["id"],
            "revision": plan["revision"],
            "status": status,
            "revisions": {
                "capacity_revision": 1,
                "ledger_revision": ledger_revision,
                "goal_revisions": {
                    goal_id: plan["input_revision_set"]["goal_revisions"][goal_id]
                    for goal_id in plan["goal_ids"]
                    if goal_id in plan["input_revision_set"].get("goal_revisions", {})
                },
            },
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def ledger(client, headers):
    response = await client.get(f"{PLANS}/ledger/{WEEK.isoformat()}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_r01_invested_time_survives_pause_cancel_and_completion(client, private_desktop):
    """R01/B01：暂停与取消不能让真实投入退出账本。"""
    owner = await register(client, "remediation-owner")
    await capacity(client, owner, 600)
    goal = await new_goal(client, owner, "R01 目标")
    plan = await draft(client, owner, goal)
    activated = await client.post(
        f"{PLANS}/{plan['id']}/activate", headers=owner, json=activate_body(plan, 0)
    )
    assert activated.status_code == 200, activated.text
    active = activated.json()

    worked = await progress(
        client, owner, active, active["actions"][0]["id"], 300, ledger_revision=1
    )
    assert worked["spent_minutes"] == 300
    assert worked["reserved_minutes"] == 180
    assert worked["available_minutes"] == 120

    paused = await status_change(client, owner, worked, "paused", 2)
    assert paused["spent_minutes"] == 300, "暂停后真实投入不应退出账本"
    assert paused["reserved_minutes"] == 0
    assert paused["available_minutes"] == 300

    resumed = await status_change(client, owner, paused, "active", 3)
    assert resumed["spent_minutes"] == 300
    assert resumed["reserved_minutes"] == 180
    assert resumed["available_minutes"] == 120

    cancelled = await status_change(client, owner, resumed, "cancelled", 4)
    assert cancelled["spent_minutes"] == 300, "取消后真实投入不应退出账本"
    assert cancelled["reserved_minutes"] == 0
    assert cancelled["available_minutes"] == 300


async def test_r03_week_plan_respects_multi_goal_ledger(client, private_desktop):
    """R03/B03：普通周计划不能绕过多目标资源准入。"""
    owner = await register(client, "remediation-owner")
    await capacity(client, owner, 600)
    goal = await new_goal(client, owner, "R03 目标")
    plan = await draft(client, owner, goal, minutes=480)
    activated = await client.post(
        f"{PLANS}/{plan['id']}/activate", headers=owner, json=activate_body(plan, 0)
    )
    assert activated.status_code == 200, activated.text

    week_plan = await client.put(
        f"/api/v1/personal/weeks/{WEEK}/plan",
        headers=owner,
        json={
            "revision": 1,
            "actions": [
                {"title": "普通周行动", "planned_minutes": 360},
            ],
        },
    )
    assert week_plan.status_code == 409, "600 容量已被多目标计划占用 480，周计划再加 360 应被拒"


async def test_r02_action_log_follows_stable_action_id_across_versions(client, private_desktop):
    """R02/B02：换 plan 版本后，稳定行动 ID 的历史投入仍属于新版本。"""
    owner = await register(client, "remediation-owner")
    await capacity(client, owner, 600)
    goal = await new_goal(client, owner, "R02 目标")
    stable_id = str(uuid.uuid4())
    plan = await draft(client, owner, goal, action_id=stable_id)
    activated = await client.post(
        f"{PLANS}/{plan['id']}/activate", headers=owner, json=activate_body(plan, 0)
    )
    assert activated.status_code == 200, activated.text
    active = activated.json()
    worked = await progress(client, owner, active, stable_id, 120, ledger_revision=1)
    paused = await status_change(client, owner, worked, "paused", 2)

    response = await client.patch(
        f"{PLANS}/draft",
        headers=owner,
        json={
            "plan_id": paused["id"],
            "revision": paused["revision"],
            "goal_ids": [goal["id"]],
            "actions": [
                {
                    "id": stable_id,
                    "title": "实践行动（调整后）",
                    "goal_ids": [goal["id"]],
                    "planned_minutes": 360,
                    "depends_on": [],
                    "origin": "manual",
                }
            ],
            "revisions": {
                "capacity_revision": 1,
                "ledger_revision": 3,
                "goal_revisions": {goal["id"]: goal["revision"]},
            },
        },
    )
    assert response.status_code == 200, response.text
    new_version = response.json()
    assert new_version["id"] != worked["id"]
    assert new_version["actions"][0]["actual_minutes"] == 120, "新版本应看到同一行动的既有投入"
