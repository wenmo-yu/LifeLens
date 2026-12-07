"""第四轮收尾 T47：导入处理进度与阶段路线采纳结果反例。"""

import json
from datetime import date
from uuid import uuid4

import httpx
import pytest

from app.core.config import get_settings

PERSONAL = "/api/v1/personal"
MODEL = PERSONAL + "/model-tasks"
WEEK = date(2026, 12, 21)


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "t47-audit-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "t47-audit-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        env.setenv("AI_PROVIDER", "local")
        env.setenv("AI_BASE_URL", "http://127.0.0.1:19879/v1")
        env.setenv("AI_MODEL", "t47-audit-model")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


@pytest.fixture
def model_output(monkeypatch):
    from app.services import personal_model as model

    output = {}

    async def send(request):
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps(output, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 20},
        })

    original = model.consent._provider

    def controlled(target):
        provider = original(target)
        provider.transport = httpx.MockTransport(send)
        return provider

    monkeypatch.setattr(model.consent, "_provider", controlled)
    return output


async def register(client):
    response = await client.post(
        "/api/v1/auth/register", json={"user_id": "t47-audit-owner", "name": "T47"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


async def grant(client, owner, selection):
    preview = await client.post(f"{MODEL}/preview", headers=owner, json=selection)
    assert preview.status_code == 200, preview.text
    response = await client.post(MODEL, headers=owner, json={
        "selection": selection, "request_key": str(uuid4()), "confirmed": True,
        "fingerprint": preview.json()["fingerprint"],
    })
    assert response.status_code == 200, response.text
    return f"{MODEL}/{response.json()['id']}"


@pytest.mark.asyncio
async def test_import_progress_counts_adoption_and_analysis(client, private_desktop, model_output):
    owner = await register(client)
    imported = await client.post(f"{PERSONAL}/imports", headers={
        **owner, "Idempotency-Key": str(uuid4()),
    }, json={"filename": "notes.md", "content": "用户：我倾向于先做小实验"})
    assert imported.status_code in (200, 201), imported.text
    batch_id = imported.json()["batch"]["id"]
    page = await client.get(
        f"{PERSONAL}/model-imports/{batch_id}/messages?offset=0&limit=10", headers=owner,
    )
    items = page.json()["items"]
    assert len(items) >= 1
    message_id = items[0]["id"]
    output = model_output
    selection = {
        "operation": "import_extract", "source_id": batch_id, "message_ids": [message_id],
    }
    task = await grant(client, owner, selection)
    output.update(candidates=[{
        "source_id": message_id, "quote": "我倾向于先做小实验", "text": "倾向小步实验",
        "kind": "preference", "uncertainty": "",
    }])
    executed = await client.post(f"{task}/run", headers=owner)
    assert executed.status_code == 200, executed.text
    result = executed.json()["result"]
    adopted = await client.post(f"{task}/extraction", headers=owner, json={
        "result": result, "selected": [{"index": 0, "text": "倾向小步实验"}],
    })
    assert adopted.status_code == 200, adopted.text

    progress = await client.get(
        f"{PERSONAL}/model-imports/{batch_id}/messages?offset=0&limit=10", headers=owner,
    )
    summary = progress.json()["summary"]
    assert summary["adopted"] >= 1, summary
    assert summary["processed"] >= 1, summary
    assert summary["unprocessed"] == summary["total"] - summary["processed"], summary
    remaining = await client.get(
        f"{PERSONAL}/model-imports/{batch_id}/messages?offset=0&limit=10&only_unprocessed=true",
        headers=owner,
    )
    assert message_id not in {item["id"] for item in remaining.json()["items"]}


@pytest.mark.asyncio
async def test_stage_plan_adoption_marks_chosen_route_and_plan(
    client, private_desktop, model_output,
):
    owner = await register(client)
    capacity = await client.put(
        f"{PERSONAL}/weeks/{WEEK.isoformat()}/capacity", headers=owner,
        json={"revision": 0, "time_zone": "Asia/Shanghai", "capacity_minutes": 600,
              "goal": "本周留出学习时间"},
    )
    assert capacity.status_code == 200, capacity.text
    goal = await client.post(PERSONAL + "/goals", headers={
        **owner, "Idempotency-Key": str(uuid4()),
    }, json={
        "request_key": str(uuid4()), "title": "完成一个实践项目", "domain": "learning",
        "priority": 3, "success_criteria": "提交可运行版本", "target_date": "2027-03-01",
        "status": "active",
    })
    assert goal.status_code == 201, goal.text
    goal_id = goal.json()["id"]
    output = model_output
    output.update({
        "horizon_weeks": 8,
        "options": [{
            "title": "项目驱动学习", "focus": "先完成一个最小实践项目",
            "milestones": [{"title": "完成骨架", "due_week": "2026-12-28",
                            "outcome": "可运行版本"}],
            "tradeoff": "减少并行阅读量", "assumptions": ["每周有六小时可用"],
            "risks": ["需求范围扩大"],
            "first_week_actions": [{
                "title": "搭建项目骨架", "goal_id": goal_id, "minutes": 120,
                "expected_outcome": "可运行的最小版本",
            }],
            "unknowns": ["后续每周容量待确认"],
        }, {
            "title": "阅读优先", "focus": "先建立知识框架", "milestones": [],
            "tradeoff": "实践延后", "assumptions": ["阅读能转化为实践"],
            "risks": ["缺少真实产出"],
            "first_week_actions": [{
                "title": "阅读两章并做笔记", "goal_id": goal_id, "minutes": 90,
                "expected_outcome": "读书笔记",
            }],
            "unknowns": [],
        }],
        "unknowns": ["第八周容量未知"],
    })
    selection = {
        "operation": "stage_plan_analysis", "week": WEEK.isoformat(),
        "horizon_weeks": 8, "goal_ids": [goal_id],
    }
    task = await grant(client, owner, selection)
    executed = await client.post(f"{task}/run", headers=owner)
    assert executed.status_code == 200, executed.text
    result = executed.json()["result"]
    chosen = next(index for index, option in enumerate(result["options"])
                  if option["feasibility"] == "feasible")
    saved = await client.post(f"{task}/stage-plan", headers=owner,
                              json={"result": result, "option": chosen})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    artifact = body["artifact"]
    structured = artifact["content"]["structured"]
    assert structured["adopted_option"] == chosen
    assert structured["adopted_plan_id"] == body["plan"]["id"]
    assert structured["adopted_title"] == result["options"][chosen]["title"]
    assert "已采纳" in artifact["content"]["markdown"]
    assert "备选" in artifact["content"]["markdown"]

@pytest.mark.asyncio
async def test_record_extraction_requires_current_source_and_confirmation(
    client, private_desktop, model_output,
):
    owner = await register(client)
    records = f"{PERSONAL}/records"
    body = "我更喜欢在早晨集中学习，下一步想写完项目说明。"
    response = await client.post(records, headers={**owner, "Idempotency-Key": str(uuid4())},
                                 json={"body": body})
    assert response.status_code == 201, response.text
    record = response.json()
    record_id = record["id"]
    selection = {"operation": "record_extract", "source_id": record_id, "revision": 1}
    task = await grant(client, owner, selection)
    model_output["candidates"] = [
        {"source_id": record_id, "quote": "在早晨集中学习",
         "text": "早晨学习", "kind": "preference"},
        {"source_id": record_id, "quote": "写完项目说明", "text": "写完项目说明", "kind": "goal"},
    ]
    executed = await client.post(f"{task}/run", headers=owner)
    assert executed.status_code == 200, executed.text
    result = executed.json()["result"]
    assert (await client.get(f"{PERSONAL}/goals", headers=owner)).json() == []
    adopted = await client.post(f"{task}/extraction", headers=owner, json={
        "result": result, "selected": [{"index": 0, "text": "早晨学习"}],
    })
    assert adopted.status_code == 200, adopted.text
    claims = (await client.get(f"{PERSONAL}/profile/claims", headers=owner)).json()
    assert any(f"record:{record_id}" in claim["source_refs"] for claim in claims)

    edited = await client.put(f"{records}/{record_id}", headers=owner, json={
        "body": "我现在更适合晚上学习。", "revision": 1, "correction": True,
    })
    assert edited.status_code == 200, edited.text
    stale = await client.post(f"{task}/extraction", headers=owner, json={
        "result": result, "selected": [{"index": 1, "text": "写完项目说明"}],
    })
    assert stale.status_code == 409, stale.text
    removed = await client.delete(f"{records}/{record_id}?revision=2", headers=owner)
    assert removed.status_code == 204, removed.text
    assert (await client.get(task, headers=owner)).status_code == 404


@pytest.mark.asyncio
async def test_decision_followup_uses_actual_choice_and_is_idempotent(client, private_desktop):
    owner = await register(client)
    route = f"{PERSONAL}/decisions"
    created = await client.post(route, headers=owner, json={
        "request_key": str(uuid4()), "question": "先做哪一个实验？", "options": ["甲", "乙"],
        "criteria": ["可逆性"], "assumptions": "两条路径预计都能本周开始",
    })
    assert created.status_code == 201, created.text
    path = f'{route}/{created.json()["id"]}'
    today = (await client.get(f"{PERSONAL}/weeks/calendar", headers=owner)).json()["today"]
    entry = {"revision": 1, "request_key": str(uuid4()), "observed_on": today,
             "outcome": "两天内得到首份结果", "learning": "先做可逆实验"}
    assert (await client.post(f"{path}/followups", headers=owner, json=entry)).status_code == 409
    decision = await client.post(f"{path}/choice", headers=owner, json={
        "revision": 1, "selected_option": "乙",
    })
    assert decision.status_code == 200, decision.text
    entry["revision"] = decision.json()["revision"]
    saved = await client.post(f"{path}/followups", headers=owner, json=entry)
    assert saved.status_code == 200, saved.text
    assert saved.json()["followups"][0]["choice"] == "乙"
    retried = await client.post(f"{path}/followups", headers=owner, json=entry)
    assert retried.json() == saved.json()
    assert (await client.post(f"{path}/followups", headers=owner, json={
        **entry, "outcome": "不同结果",
    })).status_code == 409

@pytest.mark.asyncio
async def test_goal_milestone_binds_week_action_and_preserves_real_outcome(client, private_desktop):
    owner = await register(client)
    week = WEEK.isoformat()
    response = await client.put(f"{PERSONAL}/weeks/{week}/capacity", headers=owner, json={
        "revision": 0, "time_zone": "Asia/Shanghai", "goal": "准备样例", "capacity_minutes": 120,
        "day_minutes": {week: 0},
    })
    assert response.status_code == 200, response.text
    week_revision = response.json()["revision"]
    response = await client.post(f"{PERSONAL}/goals", headers=owner, json={
        "request_key": str(uuid4()), "title": "完成项目", "domain": "personal", "priority": 1,
    })
    assert response.status_code == 201, response.text
    goal_id = response.json()["id"]
    entry = {
        "id": str(uuid4()), "stage": "练习", "title": "完成样例",
        "expected_outcome": "样例通过测试", "actual_outcome": "3 项测试通过",
    }
    response = await client.patch(f"{PERSONAL}/goals/{goal_id}", headers=owner, json={
        "revision": 1, "milestones": [entry],
    })
    assert response.status_code == 200, response.text
    action = {"title": "编写样例", "goal_ids": [goal_id], "planned_minutes": 30}
    plan_input = {
        "week_start": week, "goal_ids": [goal_id],
        "revisions": {"capacity_revision": week_revision, "ledger_revision": 0,
                      "goal_revisions": {goal_id: 2}},
    }
    valid = await client.post(f"{PERSONAL}/plans", headers=owner, json={
        **plan_input, "request_key": str(uuid4()),
        "actions": [{**action, "milestone_id": entry["id"]}],
    })
    assert valid.status_code == 201, valid.text
    assert valid.json()["feasibility"] == "feasible"
    assert valid.json()["actions"][0]["milestone_id"] == entry["id"]
    invalid = await client.post(f"{PERSONAL}/plans", headers=owner, json={
        **plan_input, "request_key": str(uuid4()),
        "actions": [{**action, "milestone_id": str(uuid4())}],
    })
    assert invalid.status_code == 201, invalid.text
    assert invalid.json()["feasibility"] == "infeasible"
    artifact = await client.post(f"{PERSONAL}/artifacts", headers=owner, json={
        "request_key": str(uuid4()), "artifact_type": "life_plan", "title": "规划报告",
    })
    assert artifact.status_code == 201, artifact.text
    assert "3 项测试通过" in artifact.json()["content"]["markdown"]
