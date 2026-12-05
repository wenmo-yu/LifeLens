"""第一轮整体整改的组合回归：资源账本、行动身份与计划生命周期。"""

import asyncio
import os
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.config import get_settings
from app.core.database import Base, get_session
from app.main import app
from app.models.personal_planning import PersonalDecisionModelTask
from app.schemas.personal_interview import InterviewAnswerInput, InterviewInput
from app.services import personal_interview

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


@pytest_asyncio.fixture(params=["sqlite", "postgres"])
async def concurrent_sessions(tmp_path, request):
    admin = None
    if request.param == "postgres":
        url = os.environ.get("LIFELENS_AGENT_TEST_POSTGRES_URL")
        if not url:
            pytest.skip("PostgreSQL service URL required for the ledger race")
        schema = f"lifelens_ledger_{uuid.uuid4().hex}"
        admin = create_async_engine(url)
        engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    else:
        database = (tmp_path / "concurrent.sqlite").as_posix()
        engine = create_async_engine(f"sqlite+aiosqlite:///{database}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    try:
        if admin is not None:
            async with admin.begin() as connection:
                await connection.execute(CreateSchema(schema))
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield sessions
    finally:
        await engine.dispose()
        if admin is not None:
            async with admin.begin() as connection:
                await connection.execute(DropSchema(schema, cascade=True, if_exists=True))
            await admin.dispose()


@pytest_asyncio.fixture
async def concurrent_client(concurrent_sessions):
    async def session():
        async with concurrent_sessions() as db:
            yield db

    try:
        app.dependency_overrides[get_session] = session
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            yield http
    finally:
        app.dependency_overrides.pop(get_session, None)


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


async def test_concurrent_plans_cannot_both_spend_same_week_capacity(
    concurrent_client, private_desktop,
):
    client = concurrent_client
    owner = await register(client, "remediation-owner")
    await capacity(client, owner, 600)
    goal = await new_goal(client, owner, "共享容量目标")
    drafts = [await draft(client, owner, goal, minutes=400) for _ in range(2)]
    responses = await asyncio.gather(*[
        client.post(f"{PLANS}/{plan['id']}/activate", headers=owner, json=activate_body(plan, 0))
        for plan in drafts
    ])
    assert sorted(response.status_code for response in responses) == [200, 409]
    ledger = await client.get(f"{PLANS}/ledger/{WEEK}", headers=owner)
    assert ledger.json()["revision"] == 1
    assert ledger.json()["reserved_minutes"] == 400


async def test_goal_archival_preserves_shared_reservation_and_actuals(client, private_desktop):
    owner = await register(client, "remediation-owner")
    await capacity(client, owner, 600)
    abandoned = await new_goal(client, owner, "应清理的私密目标")
    continuing = await new_goal(client, owner, "仍在进行的目标")
    both = [abandoned["id"], continuing["id"]]
    draft_response = await client.post(PLANS, headers=owner, json={
        "request_key": key(), "week_start": WEEK.isoformat(), "goal_ids": both,
        "actions": [
            {"title": "共同任务", "goal_ids": both, "planned_minutes": 240},
            {"title": "独占任务", "goal_ids": [abandoned["id"]], "planned_minutes": 180},
        ],
        "revisions": {"capacity_revision": 1, "ledger_revision": 0,
                      "goal_revisions": {goal_id: 1 for goal_id in both}},
    })
    assert draft_response.status_code == 201, draft_response.text
    plan = draft_response.json()
    activated = await client.post(
        f"{PLANS}/{plan['id']}/activate", headers=owner, json=activate_body(plan, 0),
    )
    assert activated.status_code == 200, activated.text
    await progress(client, owner, activated.json(), plan["actions"][1]["id"], 50)
    report = await client.post("/api/v1/personal/artifacts", headers=owner, json={
        "request_key": key(), "artifact_type": "life_plan", "title": "测试报告",
    })
    assert report.status_code == 201
    goal_path = f"{GOALS}/{abandoned['id']}"
    archive = await client.patch(
        goal_path, headers=owner, json={"revision": 1, "status": "cancelled"},
    )
    assert archive.status_code == 200, archive.text
    current = (await client.get(f"{PLANS}/{plan['id']}", headers=owner)).json()
    assert current["status"] == "active"
    assert current["goal_ids"] == [continuing["id"]]
    assert current["reserved_minutes"] == 240
    assert current["spent_minutes"] == 50
    assert (await client.get(goal_path, headers=owner)).status_code == 200
    deleted = await client.delete(goal_path, headers=owner, params={"revision": 2})
    assert deleted.status_code == 204, deleted.text
    artifact = f"/api/v1/personal/artifacts/{report.json()['id']}"
    assert (await client.get(artifact + "/export", headers=owner)).status_code == 404
    account = await client.get("/api/v1/privacy/remediation-owner/export", headers=owner)
    assert account.status_code == 200 and abandoned["title"] not in account.text


async def test_superseded_draft_and_unrelated_replacements_cannot_activate(client, private_desktop):
    owner = await register(client, "remediation-owner")
    await capacity(client, owner, 600)
    goal = await new_goal(client, owner, "计划版本目标")
    old = await draft(client, owner, goal, minutes=400)
    other = await draft(client, owner, goal, minutes=400)
    updated = await client.patch(PLANS + "/draft", headers=owner, json={
        "plan_id": old["id"], "revision": old["revision"], "goal_ids": old["goal_ids"],
        "actions": [{"title": "调整后的任务", "planned_minutes": 400}],
        "revisions": old["input_revision_set"],
    })
    assert updated.status_code == 200, updated.text
    reply = await client.post(
        f"{PLANS}/{old['id']}/activate", headers=owner, json=activate_body(old, 0),
    )
    assert reply.status_code == 409
    existing = updated.json()
    active = await client.post(
        f"{PLANS}/{existing['id']}/activate", headers=owner, json=activate_body(existing, 0),
    )
    assert active.status_code == 200, active.text
    request = activate_body(other, 1)
    request["replaces"] = [existing["actions"][0]["id"]]
    illegal = await client.post(f"{PLANS}/{other['id']}/activate", headers=owner, json=request)
    assert illegal.status_code == 409
    ledger = await client.get(f"{PLANS}/ledger/{WEEK}", headers=owner)
    assert ledger.json()["reserved_minutes"] == 400
    assert ledger.json()["revision"] == 1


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


async def test_pending_source_preserves_active_plan_and_actuals(
    concurrent_client, concurrent_sessions, private_desktop,
):
    client = concurrent_client
    user = "planning-source-review"
    owner = await register(client, user)
    await capacity(client, owner, 600)
    goal = await new_goal(client, owner, "保留实际投入")
    active_draft = await draft(client, owner, goal, minutes=200)
    next_draft = await draft(client, owner, goal, minutes=200)
    activated = await client.post(f"{PLANS}/{active_draft['id']}/activate", headers=owner,
                                  json=activate_body(active_draft, 0))
    assert activated.status_code == 200
    active = activated.json()
    async with concurrent_sessions.begin() as db:
        interview = await personal_interview.create_interview(db, user, InterviewInput(
            request_key=uuid.uuid4(), topic="目标来源", questions=["要练习什么？"],
        ))
        question = interview.questions[0].id
        interview = await personal_interview.answer_question(
            db, user, interview.id, InterviewAnswerInput(
                request_key=uuid.uuid4(), revision=interview.revision,
                question_id=question, answer="原答案",
            ),
        )
        now = datetime.now(UTC)
        db.add(PersonalDecisionModelTask(
            user_id=user, id=key(), actor_token_id=key(), decision_id=interview.id,
            decision_revision=interview.revision, fingerprint="b" * 64, status="applied",
            created_at=now, expires_at=now, operation="interview_extract",
            authorization={"applied_targets": [
                {"kind": "goal", "id": goal["id"], "source_item": question},
            ]},
        ))
        await db.flush()
        await personal_interview.answer_question(db, user, interview.id, InterviewAnswerInput(
            request_key=uuid.uuid4(), revision=interview.revision,
            question_id=question, answer="已修正",
        ))
    recorded = await progress(client, owner, active, active["actions"][0]["id"], 35)
    assert recorded["status"] == "active" and recorded["spent_minutes"] == 35
    blocked = await client.post(
        f"{PLANS}/{next_draft['id']}/activate", headers=owner,
        json=activate_body(next_draft, recorded["ledger_revision"]),
    )
    assert blocked.status_code == 409 and "复核" in blocked.json()["detail"]
    cancelled = await status_change(
        client, owner, recorded, "cancelled", recorded["ledger_revision"],
    )
    assert cancelled["spent_minutes"] == 35 and cancelled["reserved_minutes"] == 0
    pending = (await client.get("/api/v1/personal/sources/pending-review", headers=owner)).json()
    confirm_url = f"/api/v1/personal/sources/pending-review/goal/{goal['id']}"
    activation_url = f"{PLANS}/{next_draft['id']}/activate"
    activation_payload = activate_body(next_draft, cancelled["ledger_revision"])
    reviewed, activation = await asyncio.gather(
        client.post(confirm_url, headers=owner,
                    json={"revision": goal["revision"], "token": pending[0]["token"]}),
        client.post(activation_url, headers=owner, json=activation_payload),
    )
    assert reviewed.status_code == 204, reviewed.text
    if activation.status_code == 409:
        assert "复核" in activation.json()["detail"]
        activation = await client.post(activation_url, headers=owner, json=activation_payload)
    assert activation.status_code == 200, activation.text
    ledger = (await client.get(f"{PLANS}/ledger/{WEEK}", headers=owner)).json()
    assert ledger["spent_minutes"] == 35 and ledger["reserved_minutes"] == 200


async def test_paused_progress_is_versioned_without_reactivating_plan(client, private_desktop):
    owner = await register(client, "remediation-owner")
    other = await register(client, "another-account")
    await capacity(client, owner, 600)
    goal = await new_goal(client, owner, "历史投入验证")
    plan = await draft(client, owner, goal, minutes=400)
    root = f"{PLANS}/{plan['id']}"
    active = await client.post(root + "/activate", headers=owner, json=activate_body(plan, 0))
    assert active.status_code == 200
    paused = await status_change(client, owner, active.json(), "paused", 1)
    original = {
        "occurred_on": WEEK.isoformat(), "actual_minutes": 30,
        "outcome": "补记的合成投入", "completed": False,
    }
    payload = {
        **original, "plan_id": plan["id"], "revision": paused["revision"],
        "historical": True, "action_id": paused["actions"][0]["id"], "request_key": key(),
        "revisions": {"capacity_revision": 1, "ledger_revision": 2},
    }
    rejected = await client.post(root + "/progress", headers=owner, json={
        **payload, "historical": False,
    })
    assert rejected.status_code == 409
    logged = await client.post(root + "/progress", headers=owner, json=payload)
    assert logged.status_code == 200, logged.text
    assert logged.json()["status"] == "paused"
    assert logged.json()["spent_minutes"] == 30 and logged.json()["reserved_minutes"] == 0
    entries = await client.get(root + "/progress", headers=owner)
    assert entries.status_code == 200 and len(entries.json()) == 1
    log = entries.json()[0]
    path = f"{root}/progress/{log['id']}"
    correction = {
        "request_key": key(), "revision": 1, "ledger_revision": 3,
        "entry": {**original, "actual_minutes": 45},
    }
    assert (await client.patch(path, headers=other, json=correction)).status_code == 404
    edited = await client.patch(path, headers=owner, json=correction)
    assert edited.status_code == 200 and edited.json()["actual_minutes"] == 45
    retry = await client.patch(path, headers=owner, json=correction)
    assert retry.json()["revision"] == 2
    replay = await client.post(root + "/progress", headers=owner, json=payload)
    assert replay.status_code == 200 and replay.json()["spent_minutes"] == 45
    withdrawn = await client.patch(path, headers=owner, json={
        "request_key": key(), "revision": 2, "ledger_revision": 4, "entry": None,
    })
    assert withdrawn.status_code == 200 and withdrawn.json()["withdrawn"]
    ledger = await client.get(f"{PLANS}/ledger/{WEEK}", headers=owner)
    assert ledger.json()["spent_minutes"] == ledger.json()["reserved_minutes"] == 0
    assert ledger.json()["revision"] == 5
    timeline = await client.get("/api/v1/personal/timeline", headers=owner)
    assert original["outcome"] not in timeline.text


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
