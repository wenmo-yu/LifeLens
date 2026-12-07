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
