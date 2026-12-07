"""第四轮收尾 T46：说明书事实责任、决策契约与来源删除生命周期反例。"""

import json
from datetime import date
from uuid import uuid4

import httpx
import pytest

from app.core.config import get_settings

PERSONAL = "/api/v1/personal"
MODEL = PERSONAL + "/model-tasks"
WEEK = date(2026, 12, 14)


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "t46-audit-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "t46-audit-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        env.setenv("AI_PROVIDER", "local")
        env.setenv("AI_BASE_URL", "http://127.0.0.1:19879/v1")
        env.setenv("AI_MODEL", "t46-audit-model")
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
        "/api/v1/auth/register", json={"user_id": "t46-audit-owner", "name": "T46"},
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


async def create_record(client, owner, body="每周三晚上有两小时学习时间"):
    created = await client.post(PERSONAL + "/records", headers={
        **owner, "Idempotency-Key": str(uuid4()),
    }, json={"body": body, "event_date": "2026-11-18"})
    assert created.status_code == 201, created.text
    return created.json()


async def create_decision(client, owner):
    created = await client.post(PERSONAL + "/decisions", headers=owner, json={
        "request_key": str(uuid4()), "question": "是否把周三晚上用于学习",
        "options": ["固定学习", "保持灵活"], "criteria": ["可持续"],
        "assumptions": "每周至少两小时",
    })
    assert created.status_code == 201, created.text
    return created.json()


async def set_capacity(client, owner):
    response = await client.put(
        f"{PERSONAL}/weeks/{WEEK.isoformat()}/capacity", headers=owner,
        json={"revision": 0, "time_zone": "Asia/Shanghai", "capacity_minutes": 600,
              "goal": "本周留出学习时间"},
    )
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_manual_analysis_facts_come_from_sources_and_insights_need_evidence(
    client, private_desktop, model_output,
):
    owner = await register(client)
    claim = await create_claim(client, owner)
    output = model_output
    selection = {
        "operation": "manual_analysis", "week": WEEK.isoformat(),
        "claim_ids": [claim["id"]], "claim_versions": {claim["id"]: claim["version_revision"]},
    }
    output.update({
        "facts": ["模型自行归纳的虚构事实"],
        "insights": [{
            "text": "没有来源的推断", "kind": "observation", "source_ids": [],
            "rationale": "模型认为如此", "uncertainty": "不确定",
        }],
        "unknowns": [],
    })
    task = await grant(client, owner, selection)
    rejected = await client.post(f"{task}/run", headers=owner)
    assert rejected.status_code == 409, rejected.text

    output.update({
        "facts": ["模型自行归纳的虚构事实"],
        "insights": [{
            "text": "偏好支持项目实践", "kind": "observation", "source_ids": [claim["id"]],
            "rationale": "来自已确认陈述", "uncertainty": "长期效果待观察",
        }],
        "unknowns": ["每周可用时间尚未确认"],
    })
    task = await grant(client, owner, selection)
    executed = await client.post(f"{task}/run", headers=owner)
    assert executed.status_code == 200, executed.text
    result = executed.json()["result"]
    assert result["facts"], "事实区必须由本地程序依据授权快照生成"
    assert all("source_id" in item for item in result["facts"]), result
    assert all("source_type" in item for item in result["facts"]), result
    assert all(item["source_id"] == claim["id"] for item in result["facts"]), result
    assert "倾向于通过项目实践学习" in json.dumps(result["facts"], ensure_ascii=False)
    assert "模型自行归纳的虚构事实" not in json.dumps(result, ensure_ascii=False)

    saved = await client.post(f"{task}/manual-analysis", headers=owner, json={"result": result})
    assert saved.status_code == 200, saved.text
    assert "已确认事实" in saved.json()["content"]["markdown"]


@pytest.mark.asyncio
async def test_decision_analysis_week_contract_full_lifecycle_and_withdrawal(
    client, private_desktop, model_output,
):
    owner = await register(client)
    decision = await create_decision(client, owner)
    await set_capacity(client, owner)
    output = model_output
    output.update({
        "paths": [{"title": "固定学习", "benefits": "形成习惯", "costs": "弹性下降",
                   "next_step": "先试两周"}],
        "unknowns": ["实际可用时长待确认"], "recommendation": "可以先试两周",
    })
    selection = {
        "operation": "decision_analysis", "week": WEEK.isoformat(),
        "decision_id": decision["id"],
    }
    task = await grant(client, owner, selection)
    executed = await client.post(f"{task}/run", headers=owner)
    assert executed.status_code == 200, executed.text
    result = executed.json()["result"]
    recovered = await client.get(task, headers=owner)
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["result"] == result
    saved = await client.post(f"{task}/decision-analysis", headers=owner,
                              json={"result": result})
    assert saved.status_code == 200, saved.text
    artifact_id = saved.json()["id"]
    artifacts = await client.get(f"{PERSONAL}/artifacts", headers=owner)
    assert artifact_id in {item["id"] for item in artifacts.json()}

    deleted = await client.delete(
        f"{PERSONAL}/decisions/{decision['id']}?revision={decision['revision']}", headers=owner,
    )
    assert deleted.status_code == 204, deleted.text
    artifacts = await client.get(f"{PERSONAL}/artifacts", headers=owner)
    assert artifact_id not in {
        item["id"] for item in artifacts.json()
    }, "来源决策删除后分析结果必须撤回"
    recovered = await client.get(task, headers=owner)
    assert recovered.status_code == 404


@pytest.mark.asyncio
async def test_record_deletion_withdraws_directly_referenced_analysis_artifact(
    client, private_desktop, model_output,
):
    owner = await register(client)
    record = await create_record(client, owner)
    output = model_output
    output.update({
        "facts": [],
        "insights": [{
            "text": "存在固定的学习窗口", "kind": "observation", "source_ids": [record["id"]],
            "rationale": "来自已保存记录", "uncertainty": "后续是否持续待观察",
        }],
        "unknowns": [],
    })
    selection = {
        "operation": "manual_analysis", "week": WEEK.isoformat(),
        "record_ids": [record["id"]],
    }
    task = await grant(client, owner, selection)
    executed = await client.post(f"{task}/run", headers=owner)
    assert executed.status_code == 200, executed.text
    result = executed.json()["result"]
    assert result["facts"] and result["facts"][0]["source_id"] == record["id"]
    saved = await client.post(f"{task}/manual-analysis", headers=owner, json={"result": result})
    assert saved.status_code == 200, saved.text
    artifact_id = saved.json()["id"]

    deleted = await client.delete(
        f"{PERSONAL}/records/{record['id']}?revision={record['revision']}", headers=owner,
    )
    assert deleted.status_code == 204, deleted.text
    artifacts = await client.get(f"{PERSONAL}/artifacts", headers=owner)
    assert artifact_id not in {item["id"] for item in artifacts.json()}
