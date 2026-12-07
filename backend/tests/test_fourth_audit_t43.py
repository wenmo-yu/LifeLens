"""第四轮 T43：个人说明书与阶段路线两条真实模型任务链路。"""

import json
from datetime import date
from uuid import uuid4

import httpx
import pytest

from app.core.config import get_settings

PERSONAL = "/api/v1/personal"
MODEL = PERSONAL + "/model-tasks"
WEEK = date(2026, 12, 7)


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "fourth-audit-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "fourth-audit-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        env.setenv("AI_PROVIDER", "local")
        env.setenv("AI_BASE_URL", "http://127.0.0.1:19879/v1")
        env.setenv("AI_MODEL", "fourth-audit-model")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


@pytest.fixture
def model_output(monkeypatch):
    from app.services import personal_model as model

    output = {}
    calls = []

    async def send(request):
        calls.append(json.loads(request.content))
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
    return output, calls


async def register(client):
    response = await client.post(
        "/api/v1/auth/register", json={"user_id": "fourth-audit-owner", "name": "T43"},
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


async def create_claim(client, owner):
    created = await client.post(PERSONAL + "/profile/claims", headers={
        **owner, "Idempotency-Key": str(uuid4()),
    }, json={
        "subject_key": "preferences.learning_method",
        "kind": "preference",
        "value": {"text": "倾向于通过项目实践学习"},
        "source_refs": ["manual:profile"],
        "privacy_scope": "personal",
        "allowed_purposes": ["self", "planning"],
    })
    assert created.status_code == 201, created.text
    claim = created.json()
    decided = await client.post(
        f"{PERSONAL}/profile/claims/{claim['id']}/decision", headers=owner,
        json={"revision": claim["version_revision"], "entity_revision": claim["entity_revision"],
              "decision": "confirm"},
    )
    assert decided.status_code == 200, decided.text
    return decided.json()


@pytest.mark.asyncio
async def test_manual_analysis_adopts_artifact_with_typed_sources(
    client, private_desktop, model_output,
):
    owner = await register(client)
    claim = await create_claim(client, owner)
    output, _calls = model_output
    output.update({
        "facts": ["用户确认倾向于项目实践学习"],
        "insights": [{
            "text": "已有偏好支持优先尝试项目驱动学习",
            "kind": "observation",
            "source_ids": [claim["id"]],
            "rationale": "陈述中明确写出偏好",
            "uncertainty": "是否长期适合仍需跟踪实际成果",
        }],
        "unknowns": ["每周可用时间尚未确认"],
    })
    selection = {
        "operation": "manual_analysis", "week": WEEK.isoformat(),
        "claim_ids": [claim["id"]], "claim_versions": {claim["id"]: claim["version_revision"]},
    }
    task = await grant(client, owner, selection)
    executed = await client.post(f"{task}/run", headers=owner)
    assert executed.status_code == 200, executed.text
    result = executed.json()["result"]
    saved = await client.post(f"{task}/manual-analysis", headers=owner, json={"result": result})
    assert saved.status_code == 200, saved.text
    artifact = saved.json()
    assert artifact["artifact_type"] == "ai_personal_manual"
    assert claim["id"] in artifact["source_refs"]
    assert artifact["input_manifest"]["model_assisted"] is True
    assert "待补充" in artifact["content"]["markdown"]


@pytest.mark.asyncio
async def test_stage_plan_adoption_creates_week_draft(client, private_desktop, model_output):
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
    output, _calls = model_output
    output.update({
        "horizon_weeks": 8,
        "options": [{
            "title": "项目驱动学习",
            "focus": "先完成一个最小实践项目",
            "milestones": [{"title": "完成骨架", "due_week": "2026-12-14",
                            "outcome": "可运行版本"}],
            "tradeoff": "减少并行阅读量",
            "assumptions": ["每周有六小时可用"],
            "risks": ["需求范围扩大"],
            "first_week_actions": [{
                "title": "搭建项目骨架", "goal_id": goal_id, "minutes": 120,
                "expected_outcome": "可运行的最小版本",
            }],
            "unknowns": ["后续每周容量待确认"],
        }, {
            "title": "阅读优先",
            "focus": "先建立知识框架",
            "milestones": [],
            "tradeoff": "实践延后",
            "assumptions": ["阅读能转化为实践"],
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
    assert result["feasibility"], "当前周必须调用程序可行性校验"
    chosen = next(index for index, option in enumerate(result["options"])
                  if option["feasibility"] == "feasible")
    saved = await client.post(f"{task}/stage-plan", headers=owner,
                              json={"result": result, "option": chosen})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["artifact"]["artifact_type"] == "stage_plan"
    assert body["plan"]["status"] == "draft"
    assert body["plan"]["actions"][0]["planned_minutes"] in (120, 90)
