import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from test_integrated_remediation import concurrent_sessions  # noqa: F401

from app.core.config import get_settings
from app.models.personal_planning import PersonalDecisionModelTask
from app.schemas.personal_planning import DecisionModelConsent
from app.schemas.personal_reflection import ReviewScheduleInput
from app.security.auth import Principal, create_access_token
from app.services import personal_decision_model as decision_model
from app.services import personal_planning as planning
from app.services import personal_ranking as ranking
from app.services import personal_reflection as reflection
from app.services import personal_review_model as scheduled_model

PERSONAL = "/api/v1/personal"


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
    return str(uuid4())


async def register(client, user_id):
    response = await client.post(
        "/api/v1/auth/register", json={"user_id": user_id, "name": "Test"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


@pytest.fixture
def personal_model_output(private_desktop, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "local")
    monkeypatch.setenv("AI_BASE_URL", "http://127.0.0.1:19876/v1")
    monkeypatch.setenv("AI_MODEL", "selected-source-test")
    get_settings.cache_clear()
    original = decision_model._provider
    output = {}
    calls = []

    async def send(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps(output, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 10},
        })

    def controlled(target):
        provider = original(target)
        provider.transport = httpx.MockTransport(send)
        return provider

    monkeypatch.setattr(decision_model, "_provider", controlled)
    return output, calls


MODEL = PERSONAL + "/model-tasks"


async def selected_model_grant(client, owner, selection):
    preview = await client.post(f"{MODEL}/preview", headers=owner, json=selection)
    assert preview.status_code == 200, preview.text
    grant = await client.post(MODEL, headers=owner, json={
        "selection": selection, "request_key": key(), "confirmed": True,
        "fingerprint": preview.json()["fingerprint"],
    })
    assert grant.status_code == 200, grant.text
    return f"{MODEL}/{grant.json()['id']}", preview.json()


async def test_selected_interview_followup_and_claim_withdrawal(client, personal_model_output):
    owner = await register(client, "remediation-owner")
    other = await register(client, "interview-model-other")
    output, calls = personal_model_output
    interview = (await client.post(PERSONAL + "/interviews", headers=owner, json={
        "request_key": key(), "topic": "怎样学得更稳", "questions": ["偏好什么方式？", "未选问题"],
    })).json()
    url = PERSONAL + "/interviews/" + interview["id"]
    selected, excluded = [item["id"] for item in interview["questions"]]
    for revision, (question, text) in enumerate((
        (selected, "我喜欢先看实例"),
        (excluded, "不发送的另一条回答"),
    ), 1):
        response = await client.post(f"{url}/answer", headers=owner, json={
            "request_key": key(), "revision": revision, "question_id": question, "answer": text,
        })
        assert response.status_code == 200, response.text
    selection = {
        "operation": "interview_followup", "source_id": interview["id"], "question_ids": [selected],
    }
    assert (await client.post(f"{MODEL}/preview", headers=other, json=selection)).status_code == 404
    task, preview = await selected_model_grant(client, owner, selection)
    assert not calls and "不发送的另一条回答" not in json.dumps(preview, ensure_ascii=False)
    output.update(question="哪种实例更容易记住？", reason="聚焦学习材料")
    result = await client.post(f"{task}/run", headers=owner)
    assert result.status_code == 200, result.text
    assert len(calls) == 1 and "不发送的另一条回答" not in json.dumps(calls, ensure_ascii=False)
    candidate = result.json()["result"]
    assert len((await client.get(url, headers=owner)).json()["questions"]) == 2
    assert (await client.post(f"{task}/run", headers=owner)).status_code == 409
    assert (await client.post(f"{task}/followup", headers=owner, json={
        **candidate, "question": "客户端篡改",
    })).status_code == 409
    adopted = await client.post(f"{task}/followup", headers=owner, json=candidate)
    assert adopted.status_code == 200, adopted.text
    assert adopted.json()["questions"][-1]["prompt"] == "哪种实例更容易记住？"

    output.clear()
    output["candidates"] = [{
        "source_id": selected, "quote": "我喜欢先看实例", "text": "偏好实例学习",
        "kind": "preference", "uncertainty": "",
    }]
    extract, _ = await selected_model_grant(
        client, owner, {**selection, "operation": "interview_extract"},
    )
    response = await client.post(f"{extract}/run", headers=owner)
    assert response.status_code == 200, response.text
    confirmed = await client.post(f"{extract}/extraction", headers=owner, json={
        "result": response.json()["result"], "selected": [{"index": 0, "text": "先用实例入门"}],
    })
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()[0]["approval_status"] == "confirmed"
    revision = adopted.json()["revision"]
    removed = await client.delete(f"{url}?revision={revision}", headers=owner)
    assert removed.status_code == 204, removed.text
    archive = await client.get("/api/v1/privacy/remediation-owner/export", headers=owner)
    assert "我喜欢先看实例" not in archive.text
    assert "先用实例入门" not in archive.text


async def test_model_plan_receipt_obeys_capacity_and_rechecks_revision(
    client, personal_model_output,
):
    owner = await register(client, "remediation-owner")
    output, calls = personal_model_output
    week = "2026-11-30"
    capacity = f"{PERSONAL}/weeks/{week}/capacity"
    saved = await client.put(capacity, headers=owner, json={
        "revision": 0, "time_zone": "UTC", "capacity_minutes": 90, "goal": "试验计划",
    })
    assert saved.status_code == 200, saved.text
    goal = (await client.post(f"{PERSONAL}/goals", headers=owner, json={
        "request_key": key(), "title": "读书", "domain": "learning", "priority": 1,
    })).json()
    selection = {"operation": "plan_options", "week": week, "goal_ids": [goal["id"]]}
    output["options"] = [
        {"title": title, "tradeoff": "假设本周时间稳定", "assumptions": [],
         "actions": [{"title": title, "minutes": minutes, "goal_id": goal["id"]}]}
        for title, minutes in (("大方案", 100), ("最小方案", 30))
    ]
    task, _ = await selected_model_grant(client, owner, selection)
    response = await client.post(f"{task}/run", headers=owner)
    assert response.status_code == 200, response.text
    candidate = response.json()["result"]
    assert [item["feasibility"] for item in candidate["options"]] == ["feasible", "infeasible"]
    assert (await client.post(f"{task}/plan", headers=owner, json={
        "result": candidate, "option": 1,
    })).status_code == 409
    updated = await client.put(capacity, headers=owner, json={
        "revision": saved.json()["revision"], "time_zone": "UTC",
        "capacity_minutes": 20, "goal": "试验计划",
    })
    assert updated.status_code == 200, updated.text
    assert (await client.post(f"{task}/plan", headers=owner, json={
        "result": candidate, "option": 0,
    })).status_code == 409
    assert len(calls) == 1


async def test_personal_assistant_recovers_turns_and_withdraws_history(
    client, personal_model_output,
):
    owner = await register(client, "remediation-owner")
    other = await register(client, "another-assistant-owner")
    output, calls = personal_model_output
    record = (await client.post(f"{PERSONAL}/records", headers={
        **owner, "Idempotency-Key": key(),
    }, json={"body": "所选原始材料"})).json()
    selection = {
        "operation": "personal_briefing", "week": "2026-11-30",
        "record_ids": [record["id"]], "goal_ids": [], "question": "如何开始？",
    }
    task, _ = await selected_model_grant(client, owner, selection)
    assert not calls
    assert (await client.get(task, headers=owner)).json()["status"] == "ready"
    assert (await client.get(task, headers=other)).status_code == 404
    output.update(
        observations=[{"text": "先用合成记录", "source_ids": [record["id"]]}], next_steps=[],
    )
    first = await client.post(f"{task}/run", headers=owner)
    assert first.status_code == 200, first.text
    recovered = await client.get(task, headers=owner)
    assert recovered.json()["result"] == first.json()["result"]
    assert recovered.headers["cache-control"] == "no-store"
    stream = await client.get(f"{task}/stream", headers=owner)
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert '"status": "completed"' in stream.text and "所选原始材料" not in stream.text

    followup = {
        **selection, "question": "下一步呢？", "history_ids": [task.rsplit("/", 1)[-1]],
    }
    second, preview = await selected_model_grant(client, owner, followup)
    assert preview["inputs"]["history"][0]["question"] == "如何开始？"
    assert preview["inputs"]["history"][0]["answer"] == output
    assert len(calls) == 1
    assert (await client.post(f"{second}/run", headers=owner)).status_code == 200
    restored = (await client.get(second, headers=owner)).json()
    assert restored["selection"]["question"] == "下一步呢？"
    assert restored["result"]["history"] == preview["inputs"]["history"]
    assert len(calls) == 2

    assert (await client.post(f"{task}/revoke", headers=owner)).status_code == 200
    assert (await client.get(second, headers=owner)).status_code == 404
    assert (await client.post(f"{MODEL}/preview", headers=owner, json=followup)).status_code == 409

    replacement, _ = await selected_model_grant(client, owner, selection)
    assert (await client.post(f"{replacement}/run", headers=owner)).status_code == 200
    removed = await client.delete(f"{PERSONAL}/records/{record['id']}?revision=1", headers=owner)
    assert removed.status_code == 204, removed.text
    assert (await client.get(replacement, headers=owner)).status_code == 404


async def test_personal_assistant_recovers_plan_approval_without_duplicate_draft(
    client, personal_model_output,
):
    owner = await register(client, "remediation-owner")
    output, calls = personal_model_output
    week = "2026-11-30"
    response = await client.put(f"{PERSONAL}/weeks/{week}/capacity", headers=owner, json={
        "revision": 0, "time_zone": "UTC", "capacity_minutes": 90, "goal": "试验计划",
    })
    assert response.status_code == 200, response.text
    goal = (await client.post(f"{PERSONAL}/goals", headers=owner, json={
        "request_key": key(), "title": "读书", "domain": "learning", "priority": 1,
    })).json()
    selection = {"operation": "plan_options", "week": week, "goal_ids": [goal["id"]]}
    output["options"] = [
        {"title": title, "tradeoff": "按剩余时间选择", "assumptions": [],
         "actions": [{"title": title, "minutes": minutes, "goal_id": goal["id"]}]}
        for title, minutes in (("完整方案", 60), ("最小方案", 30))
    ]
    task, _ = await selected_model_grant(client, owner, selection)
    assert (await client.post(f"{task}/run", headers=owner)).status_code == 200
    recovered = await client.get(task, headers=owner)
    assert recovered.status_code == 200, recovered.text
    payload = {"option": 0, "result": recovered.json()["result"]}
    saved = await client.post(f"{task}/plan", headers=owner, json=payload)
    assert saved.status_code == 200 and saved.json()["status"] == "draft"
    draft = saved.json()["id"]
    retry = await client.post(f"{task}/plan", headers=owner, json=payload)
    assert retry.status_code == 200 and retry.json()["id"] == draft
    recovered = await client.get(task, headers=owner)
    assert recovered.json()["status"] == "applied" and recovered.json()["plan_id"] == draft
    assert "result" not in recovered.json()
    reused = await client.post(f"{task}/plan", headers=owner, json={**payload, "option": 1})
    assert reused.status_code == 409
    plans = await client.get(f"{PERSONAL}/plans?week={week}", headers=owner)
    assert [plan["id"] for plan in plans.json()] == [draft]
    assert len(calls) == 1


async def test_personal_external_ranking_sends_only_accepted_text_and_discards_revoked_result(
    client, private_desktop, monkeypatch,
):
    monkeypatch.setenv("PERSONAL_RETRIEVAL_BASE_URL", "https://ranking.example.test/v1")
    monkeypatch.setenv("PERSONAL_EMBEDDING_MODEL", "synthetic-embedding")
    monkeypatch.setenv("PERSONAL_RERANK_MODEL", "synthetic-rerank")
    get_settings.cache_clear()
    owner = await register(client, "remediation-owner")
    other = await register(client, "ranking-other")
    sent = []
    entered = asyncio.Event()
    resume = asyncio.Event()

    async def respond(request):
        sent.append((request.url.path, json.loads(request.content)))
        if request.url.path == "/v1/embeddings":
            return httpx.Response(200, json={"data": [
                {"index": 2, "embedding": [1, 0]},
                {"index": 0, "embedding": [1, 0]},
                {"index": 1, "embedding": [0, 1]},
            ], "usage": {"total_tokens": 16}})
        entered.set()
        await asyncio.wait_for(resume.wait(), timeout=10)
        return httpx.Response(200, json={"results": [
            {"index": 0, "relevance_score": 0.9}, {"index": 1, "relevance_score": 0.2},
        ]})

    monkeypatch.setattr(ranking, "_client", lambda timeout: httpx.AsyncClient(
        timeout=timeout, transport=httpx.MockTransport(respond),
    ))
    selected = []
    for text in ("复盘笔记", "早间练习", "没有勾选的私密记录"):
        result = await client.post(f"{PERSONAL}/records", headers={
            **owner, "Idempotency-Key": key(),
        }, json={"body": text})
        assert result.status_code == 201, result.text
        selected.append(result.json()["id"])

    selection = {
        "operation": "personal_embedding", "query": "练习", "record_ids": selected[:2],
    }
    assert (await client.post(f"{MODEL}/preview", headers=other, json=selection)).status_code == 404
    task, preview = await selected_model_grant(client, owner, selection)
    assert preview["inputs"] == {"query": "练习", "documents": ["复盘笔记", "早间练习"]}
    assert not sent
    result = await client.post(f"{task}/run", headers=owner)
    assert result.status_code == 200, result.text
    assert result.json()["result"] == {"record_ids": [selected[1], selected[0]]}
    assert result.json()["usage"] == {"input_tokens": 16}
    assert sent == [("/v1/embeddings", {"model": "synthetic-embedding", "input": [
        "练习", "复盘笔记", "早间练习",
    ]})]
    assert (await client.post(f"{task}/run", headers=owner)).status_code == 409

    selection["operation"] = "personal_rerank"
    interrupted, _ = await selected_model_grant(client, owner, selection)
    active = asyncio.create_task(client.post(f"{interrupted}/run", headers=owner))
    try:
        await asyncio.wait_for(entered.wait(), timeout=10)
        revoked = await client.post(f"{interrupted}/revoke", headers=owner)
        assert revoked.status_code == 200
    finally:
        resume.set()
    assert (await active).status_code == 409
    assert sent[-1] == ("/v1/rerank", {
        "model": "synthetic-rerank", "query": "练习", "documents": ["复盘笔记", "早间练习"],
    })

    stale, _ = await selected_model_grant(client, owner, selection)
    deleted = await client.delete(f"{PERSONAL}/records/{selected[0]}?revision=1", headers=owner)
    assert deleted.status_code == 204, deleted.text
    assert (await client.post(f"{stale}/run", headers=owner)).status_code == 404
    assert len(sent) == 2


async def test_import_extraction_routes_candidates_and_withdraws_links(
    client, personal_model_output,
):
    owner = await register(client, "remediation-owner")
    output, calls = personal_model_output
    original = "我做过一个离线计时器，也打算改进操作界面。"
    imported = await client.post(f"{PERSONAL}/imports", headers={
        **owner, "Idempotency-Key": key(),
    }, json={
        "filename": "fixture.json", "create_proposals": False,
        "content": json.dumps({"messages": [
            {"id": "self:01", "role": "user", "content": original},
            {"id": "assistant:02", "role": "assistant", "content": "你还担任过高管。"},
        ]}, ensure_ascii=False),
    })
    assert imported.status_code == 201, imported.text
    batch = imported.json()["batch"]["id"]
    messages = (await client.get(
        f"{PERSONAL}/model-imports/{batch}/messages", headers=owner,
    )).json()
    assert [item["content"] for item in messages["items"]] == [original]
    message_id = messages["items"][0]["id"]
    selection = {"operation": "import_extract", "source_id": batch, "message_ids": [message_id]}
    task, _ = await selected_model_grant(client, owner, selection)
    assert not calls
    output["candidates"] = [
        {"source_id": message_id, "quote": original, "text": title, "kind": kind}
        for title, kind in (("完成过计时器", "career"), ("改进界面", "goal"))
    ]
    generated = await client.post(f"{task}/run", headers=owner)
    assert generated.status_code == 200, generated.text
    assert "你还担任过高管" not in json.dumps(calls, ensure_ascii=False)
    selection = {
        "result": generated.json()["result"],
        "selected": [
            {"index": 1, "text": "合成目标界面"},
            {"index": 0, "text": "合成项目细节"},
        ],
    }
    rejected = await client.post(f"{task}/extraction", headers=owner, json=selection)
    assert rejected.status_code == 409, rejected.text
    assert (await client.get(f"{PERSONAL}/goals", headers=owner)).json() == []
    selection["selected"][1].update(career_title="合成计时器", career_section="project")
    approved = await client.post(f"{task}/extraction", headers=owner, json=selection)
    assert approved.status_code == 200, approved.text
    assert [item["kind"] for item in approved.json()] == ["goal", "career"]
    career = "/api/v1/career/remediation-owner/dossier"
    assert (await client.get(career, headers=owner)).json()["entries"][0]["title"] == "合成计时器"
    response = await client.delete(f"{PERSONAL}/imports/{batch}", headers=owner)
    assert response.status_code == 204, response.text
    assert (await client.get(f"{PERSONAL}/goals", headers=owner)).json() == []
    assert (await client.get(career, headers=owner)).json()["entries"] == []


async def test_model_replan_keeps_logged_action_and_original_plan_history(
    client, personal_model_output,
):
    owner = await register(client, "remediation-owner")
    output, _ = personal_model_output
    week = "2026-11-30"
    capacity = await client.put(f"{PERSONAL}/weeks/{week}/capacity", headers=owner, json={
        "revision": 0, "time_zone": "UTC", "capacity_minutes": 90, "goal": "保留已做工作",
    })
    assert capacity.status_code == 200, capacity.text
    goal = (await client.post(f"{PERSONAL}/goals", headers=owner, json={
        "request_key": key(), "title": "完成练习", "domain": "learning", "priority": 1,
    })).json()
    goals = [goal["id"]]
    revisions = {
        "capacity_revision": capacity.json()["revision"], "ledger_revision": 0,
        "goal_revisions": {goal["id"]: goal["revision"]},
    }
    saved = await client.post(f"{PERSONAL}/plans", headers=owner, json={
        "request_key": key(), "week_start": week, "revisions": revisions, "goal_ids": goals,
        "actions": [{"title": "已有行动", "goal_ids": goals, "planned_minutes": 30}],
    })
    assert saved.status_code == 201, saved.text
    original = saved.json()
    path = f"{PERSONAL}/plans/{original['id']}"
    current = {"revision": original["revision"], "plan_id": original["id"], "revisions": revisions}
    activated = await client.post(f"{path}/activate", headers=owner, json=current)
    assert activated.status_code == 200, activated.text
    current["revision"] = activated.json()["revision"]
    revisions["ledger_revision"] = activated.json()["ledger_revision"]
    action_id = original["actions"][0]["id"]
    logged = await client.post(f"{path}/progress", headers=owner, json={
        **current, "request_key": key(), "action_id": action_id,
        "actual_minutes": 15, "occurred_on": week,
    })
    assert logged.status_code == 200, logged.text
    current["revision"] = logged.json()["revision"]
    revisions["ledger_revision"] = logged.json()["ledger_revision"]
    paused = await client.post(
        f"{path}/status", headers=owner, json={**current, "status": "paused"},
    )
    assert paused.status_code == 200, paused.text

    output["options"] = [
        {"title": label, "tradeoff": "核对原有投入", "assumptions": [],
         "actions": [{"goal_id": goal["id"], "title": label, "minutes": minutes}]}
        for label, minutes in (("短练习", 20), ("长练习", 50))
    ]
    task, preview = await selected_model_grant(client, owner, {
        "operation": "plan_options", "week": week, "goal_ids": goals, "plan_id": original["id"],
    })
    assert preview["inputs"]["adjustment"]["pinned_actions"][0]["id"] == action_id
    response = await client.post(f"{task}/run", headers=owner)
    assert response.status_code == 200, response.text
    adopted = await client.post(f"{task}/plan", headers=owner, json={
        "result": response.json()["result"], "option": 0,
    })
    assert adopted.status_code == 200, adopted.text
    new_plan = adopted.json()
    assert new_plan["logical_key"] == original["logical_key"] and new_plan["status"] == "draft"
    assert new_plan["actions"][0]["id"] == action_id
    assert new_plan["actions"][0]["actual_minutes"] == 15
    assert (await client.get(path, headers=owner)).json()["status"] == "superseded"


async def test_recurring_review_requires_model_consent_and_clears_draft_advice(
    session_factory, personal_model_output, monkeypatch,
):
    output, calls = personal_model_output
    output.update(observations=["统计仅记载已知投入。"], next_steps=["检查下周容量"])
    owner = "review-model-owner"
    async with session_factory() as db:
        token, _ = await create_access_token(db, user_id=owner, name="owner", scopes=["manage"])
        actor = Principal(owner, token.id, tuple(token.scopes))
        schedule = await reflection.save_review_schedule(db, owner, ReviewScheduleInput(
            period_type="week", period_start=date(2026, 10, 5), status="active",
        ))
        await db.commit()
        first = await reflection.trigger_due_reviews(db, today=date(2026, 11, 30))
        await db.commit()
        assert first[0].period_start == date(2026, 11, 30)
    assert not await scheduled_model.process_one(session_factory)
    assert calls == []
    async with session_factory() as db:
        preview = await scheduled_model.preview(db, owner, schedule.id, 30)
        await scheduled_model.change_grant(db, actor, schedule.id, 30, DecisionModelConsent(
            request_key=key(), confirmed=True, fingerprint=preview["fingerprint"],
        ))
        await reflection.trigger_due_reviews(db, today=date(2026, 12, 7))
        await db.commit()
    assert calls == []
    assert await scheduled_model.process_one(session_factory)
    assert not await scheduled_model.process_one(session_factory)
    assert len(calls) == 1
    sent = json.loads(calls[0]["messages"][-1]["content"])
    assert set(sent) == {"period_start", "period_end", "summary"}
    assert set(sent["summary"]) == set(scheduled_model.FIELDS)
    async with session_factory() as db:
        drafts = await reflection.list_reviews(db, owner)
        latest = next(item for item in drafts if item.period_start == date(2026, 11, 30))
        assert latest.status == "draft" and latest.input_snapshot["model_advice"]["next_steps"]
        await scheduled_model.change_grant(db, actor, schedule.id, 30, None)
        updated = await reflection.read_review(db, owner, latest.id)
        assert "model_advice" not in updated.input_snapshot

    original_provider = decision_model._provider
    arrived, released = asyncio.Event(), asyncio.Event()

    def delayed_provider(target):
        provider = original_provider(target)
        call = provider.generate_json_with_usage

        async def delayed_call(**kwargs):
            result = await call(**kwargs)
            arrived.set()
            await released.wait()
            return result

        provider.generate_json_with_usage = delayed_call
        return provider

    monkeypatch.setattr(decision_model, "_provider", delayed_provider)
    async with session_factory() as db:
        preview = await scheduled_model.preview(db, owner, schedule.id, 30)
        await scheduled_model.change_grant(db, actor, schedule.id, 30, DecisionModelConsent(
            request_key=key(), confirmed=True, fingerprint=preview["fingerprint"],
        ))
        await reflection.trigger_due_reviews(db, today=date(2026, 12, 14))
        await db.commit()
    running = asyncio.create_task(scheduled_model.process_one(session_factory))
    try:
        await asyncio.wait_for(arrived.wait(), 5)
        async with session_factory() as db:
            await scheduled_model.change_grant(db, actor, schedule.id, 30, None)
    finally:
        released.set()
        assert await asyncio.wait_for(running, 5)
    async with session_factory() as db:
        drafts = await reflection.list_reviews(db, owner)
        latest = next(item for item in drafts if item.period_start == date(2026, 12, 7))
        assert "model_advice" not in latest.input_snapshot


async def test_q22_competing_schedulers_fence_model_switch_and_abandoned_send(
    concurrent_sessions, personal_model_output, monkeypatch,  # noqa: F811
):
    output, calls = personal_model_output
    output.update(observations=["合成观察"], next_steps=["校对"])
    owner = "competing-review-workers"
    async with concurrent_sessions() as db:
        token, _ = await create_access_token(db, user_id=owner, name="owner", scopes=["manage"])
        actor = Principal(owner, token.id, tuple(token.scopes))
        schedule = await reflection.save_review_schedule(db, owner, ReviewScheduleInput(
            period_type="week", period_start=date(2026, 11, 23), status="active",
        ))
        preview = await scheduled_model.preview(db, owner, schedule.id, 30)
        await scheduled_model.change_grant(db, actor, schedule.id, 30, DecisionModelConsent(
            request_key=key(), confirmed=True, fingerprint=preview["fingerprint"],
        ))
        await reflection.trigger_due_reviews(db, today=date(2026, 11, 30))
        await db.commit()

    provider_factory = decision_model._provider
    arrived = asyncio.Event()
    release = asyncio.Event()

    def delayed(target):
        provider = provider_factory(target)
        send = provider.generate_json_with_usage

        async def wait_after_send(**kwargs):
            result = await send(**kwargs)
            arrived.set()
            await release.wait()
            return result

        provider.generate_json_with_usage = wait_after_send
        return provider

    monkeypatch.setattr(decision_model, "_provider", delayed)
    workers = [
        asyncio.create_task(scheduled_model.process_one(concurrent_sessions)) for _ in range(2)
    ]
    try:
        await asyncio.wait_for(arrived.wait(), 10)
        done, _ = await asyncio.wait(workers, timeout=10, return_when=asyncio.FIRST_COMPLETED)
        assert len(done) == 1 and len(calls) == 1
        monkeypatch.setenv("AI_MODEL", "replacement-scheduled-model")
        get_settings.cache_clear()
    finally:
        release.set()
        await asyncio.wait_for(asyncio.gather(*workers), 10)
    async with concurrent_sessions() as db:
        reviews = await reflection.list_reviews(db, owner)
        assert len(reviews) == 1 and "model_advice" not in reviews[0].input_snapshot
        task = await db.scalar(select(PersonalDecisionModelTask).where(
            PersonalDecisionModelTask.user_id == owner,
            PersonalDecisionModelTask.operation == scheduled_model.OPERATION,
        ))
        assert task.status == "failed"
        # Simulate an orphaned admitted row after a Worker exits without committing.
        task.status = "admitted"
        task.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await db.commit()
    assert not await scheduled_model.process_one(concurrent_sessions)
    assert len(calls) == 1
    async with concurrent_sessions() as db:
        schedules = await reflection.list_review_schedules(db, owner)
        assert schedules[0].latest_model_status == "unknown"


async def test_decision_private_data_has_no_dispatch_without_task_consent(
    client, private_desktop, monkeypatch
):
    owner = await register(client, "remediation-owner")
    result = await client.post(PERSONAL + "/decisions", headers=owner, json={
        "request_key": key(), "question": "仅本机知晓的问题", "options": ["A", "B"],
    })
    assert result.status_code == 201, result.text

    class NetworkProvider:
        @property
        def diagnostics(self):
            return {"provider": "external"}

        async def generate_json(self, **kwargs):
            pytest.fail("Private decision details were dispatched without authorization")

    monkeypatch.setattr(planning, "get_llm_provider", lambda role: NetworkProvider())
    decision = result.json()
    result = await client.post(f"{PERSONAL}/decisions/{decision['id']}/candidate", headers=owner)
    assert result.status_code == 409, result.text


@pytest.fixture
def model_transport(private_desktop, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openai_compatible")
    monkeypatch.setenv("AI_BASE_URL", "https://model.example.test/v1")
    monkeypatch.setenv("AI_API_KEY", "synthetic-transport-only")
    monkeypatch.setenv("AI_MODEL", "consent-test")
    get_settings.cache_clear()
    original = decision_model._provider
    calls = []
    arrived = asyncio.Event()
    released = asyncio.Event()
    released.set()

    async def send(request):
        calls.append((str(request.url), json.loads(request.content)))
        arrived.set()
        await released.wait()
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps({
                "selected_option": "B", "rationale": "合成候选理由",
            })}}],
            "usage": {"prompt_tokens": 99, "completion_tokens": 10},
        })

    def controlled(target):
        provider = original(target)
        provider.transport = httpx.MockTransport(send)
        return provider

    monkeypatch.setattr(decision_model, "_provider", controlled)
    return calls, arrived, released


async def decision_preview(client, owner):
    created = await client.post(PERSONAL + "/decisions", headers=owner, json={
        "request_key": key(), "question": "仅供本次测试的问题", "options": ["A", "B"],
        "criteria": ["时间"], "assumptions": "每周两小时",
    })
    assert created.status_code == 201, created.text
    path = PERSONAL + f"/decisions/{created.json()['id']}"
    preview = await client.get(path + "/model-preview", headers=owner)
    assert preview.status_code == 200, preview.text
    return path, preview.json()


async def consent(client, owner, path, preview):
    payload = {"request_key": key(), "confirmed": True, "fingerprint": preview["fingerprint"]}
    response = await client.post(path + "/model-tasks", headers=owner, json=payload)
    assert response.status_code == 200, response.text
    return PERSONAL + f"/decision-model-tasks/{response.json()['id']}", payload


async def test_authorization_limits_dispatch_to_one_owner_task_and_budget(client, model_transport):
    calls, _, _ = model_transport
    owner = await register(client, "remediation-owner")
    other = await register(client, "other-owner")
    path, preview = await decision_preview(client, owner)
    assert preview["target"]["endpoint"] == "https://model.example.test/v1/chat/completions"
    capability = await client.get(PERSONAL + "/decisions/candidate-capability", headers=owner)
    assert capability.json() == {"offline_demo": False, "task_consent": True}
    scoped = await client.post("/api/v1/auth/tokens", headers=owner, json={
        "user_id": "remediation-owner", "name": "Writer", "scopes": ["read", "write"],
    })
    writer = {"Authorization": "Bearer " + scoped.json()["token"]}
    assert (await client.get(path + "/model-preview", headers=writer)).status_code == 403
    assert (await client.get(path + "/model-preview", headers=other)).status_code == 404
    assert (await client.post(path + "/candidate", headers=owner)).status_code == 409
    task, original = await consent(client, owner, path, preview)
    assert not calls
    assert (await client.post(task + "/run", headers=other)).status_code == 404
    assert (await client.post(task + "/run", headers=writer)).status_code == 403
    response = await client.post(task + "/run", headers=owner)
    assert response.status_code == 200 and response.json()["selected_option"] == "B"
    assert (await client.post(task + "/run", headers=owner)).status_code == 409
    replay = await client.post(path + "/model-tasks", headers=owner, json=original)
    assert replay.status_code == 200 and replay.json()["status"] == "completed"
    assert len(calls) == 1
    endpoint, sent = calls[0]
    assert endpoint == preview["target"]["endpoint"]
    disclosed = json.loads(sent["messages"][-1]["content"])
    assert disclosed == {field: preview[field] for field in (
        "question", "options", "criteria", "assumptions",
    )}
    assert sent["max_tokens"] == preview["target"]["max_output_tokens"] == 512
    assert len(json.dumps(sent["messages"], ensure_ascii=False).encode()) < 12_000
    decisions = await client.get(PERSONAL + "/decisions", headers=owner)
    assert decisions.json()[0]["selected_option"] is None
    export = await client.get("/api/v1/privacy/remediation-owner/export", headers=owner)
    assert export.status_code == 200
    audit = export.json()["personal_planning"][0]["personal_decision_model_tasks"][0]
    assert audit["usage"] == {"input_tokens": 99, "output_tokens": 10}
    assert "actor_token_id" not in audit and "fingerprint" not in audit
    assert "合成候选理由" not in export.text and "synthetic-transport-only" not in export.text


async def test_provider_changes_and_expiry_reject_before_dispatch(
    client, model_transport, monkeypatch,
):
    calls, _, _ = model_transport
    owner = await register(client, "remediation-owner")
    path, preview = await decision_preview(client, owner)
    task, payload = await consent(client, owner, path, preview)
    monkeypatch.setenv("AI_BASE_URL", "https://other-model.example.test/v1")
    get_settings.cache_clear()
    assert (await client.post(task + "/run", headers=owner)).status_code == 409
    stale = await client.post(path + "/model-tasks", headers=owner, json=payload)
    assert stale.status_code == 409
    current = (await client.get(path + "/model-preview", headers=owner)).json()
    monkeypatch.setattr(decision_model, "TASK_TTL", timedelta(seconds=-1))
    expired, _ = await consent(client, owner, path, current)
    assert (await client.post(expired + "/run", headers=owner)).status_code == 409
    assert not calls


async def test_inflight_revocation_discards_response_and_prevents_replays(client, model_transport):
    calls, arrived, released = model_transport
    owner = await register(client, "remediation-owner")
    path, preview = await decision_preview(client, owner)
    task, _ = await consent(client, owner, path, preview)
    released.clear()
    running = asyncio.create_task(client.post(task + "/run", headers=owner))
    try:
        await asyncio.wait_for(arrived.wait(), timeout=3)
        duplicate = await client.post(task + "/run", headers=owner)
        assert duplicate.status_code == 409
        revoked = await client.post(task + "/revoke", headers=owner)
        assert revoked.status_code == 200 and revoked.json()["status"] == "revoked"
    finally:
        released.set()
        result = await asyncio.wait_for(running, timeout=3)
    assert result.status_code == 409, result.text
    assert "合成候选理由" not in result.text
    assert (await client.post(task + "/run", headers=owner)).status_code == 409
    assert len(calls) == 1


async def test_revocation_during_dispatch_preparation_stops_actual_transport(
    client, model_transport, monkeypatch,
):
    calls, _, _ = model_transport
    owner = await register(client, "remediation-owner")
    path, preview = await decision_preview(client, owner)
    task, _ = await consent(client, owner, path, preview)
    factory = decision_model._provider
    prepared = asyncio.Event()
    released = asyncio.Event()

    def delayed(target):
        provider = factory(target)
        generate = provider.generate_json_with_usage

        async def wait_before_client(**kwargs):
            prepared.set()
            await released.wait()
            return await generate(**kwargs)

        provider.generate_json_with_usage = wait_before_client
        return provider

    monkeypatch.setattr(decision_model, "_provider", delayed)
    running = asyncio.create_task(client.post(task + "/run", headers=owner))
    try:
        await asyncio.wait_for(prepared.wait(), timeout=3)
        assert (await client.post(task + "/revoke", headers=owner)).status_code == 200
    finally:
        released.set()
        result = await asyncio.wait_for(running, timeout=3)
    assert result.status_code == 409
    assert not calls


async def test_decision_deletion_revokes_inflight_task_and_dependent_output(
    client, model_transport,
):
    calls, arrived, released = model_transport
    owner = await register(client, "remediation-owner")
    path, preview = await decision_preview(client, owner)
    task, _ = await consent(client, owner, path, preview)
    report = await client.post(PERSONAL + "/artifacts", headers=owner, json={
        "request_key": key(), "artifact_type": "decision_memo", "title": "合成备忘录",
    })
    assert report.status_code == 201
    released.clear()
    running = asyncio.create_task(client.post(task + "/run", headers=owner))
    try:
        await asyncio.wait_for(arrived.wait(), timeout=3)
        removed = await client.delete(path, headers=owner, params={"revision": 1})
        assert removed.status_code == 204
    finally:
        released.set()
        finished = await asyncio.wait_for(running, timeout=3)
    assert finished.status_code == 404 and "合成候选理由" not in finished.text
    artifact_url = PERSONAL + f"/artifacts/{report.json()['id']}/export"
    assert (await client.get(artifact_url, headers=owner)).status_code == 404
    export = await client.get("/api/v1/privacy/remediation-owner/export", headers=owner)
    assert export.status_code == 200 and preview["question"] not in export.text
    assert export.json()["personal_planning"][0]["personal_decision_model_tasks"] == []
    assert len(calls) == 1


async def test_record_sources_reject_wrong_owner_and_revoke_claims(
    client, private_desktop
):
    owner = await register(client, "remediation-owner")
    other = await register(client, "remediation-other")
    response = await client.post(PERSONAL + "/records", headers={**owner, "Idempotency-Key": key()},
                                 json={"body": "不可继续披露的合成原文"})
    assert response.status_code == 201, response.text
    record = response.json()
    path = PERSONAL + "/profile/claims"
    draft = {"subject_key": "reflection.note", "kind": "reflection",
             "value": {"text": "不可继续披露的合成原文"}}

    async def save(auth, ref):
        return await client.post(path, headers={**auth, "Idempotency-Key": key()},
                                 json={**draft, "source_refs": [ref]})

    assert (await save(other, f"record:{record['id']}:1")).status_code == 409
    assert (await save(owner, f"record:{record['id']}:27")).status_code == 409
    claimed = (await save(owner, f"record:{record['id']}:1")).json()
    confirmed = await client.post(f"{path}/{claimed['id']}/decision", headers=owner,
                                  json={"revision": claimed["revision"], "decision": "confirm"})
    assert confirmed.status_code == 200, confirmed.text
    gone = await client.delete(f"{PERSONAL}/records/{record['id']}", headers=owner,
                               params={"revision": record["revision"]})
    assert gone.status_code == 204, gone.text
    assert (await client.get(f"{path}/{claimed['id']}", headers=owner)).status_code == 404
    assert (await save(owner, f"record:{record['id']}:1")).status_code == 409


async def test_import_retry_returns_the_same_claim_ids(client, private_desktop):
    owner = await register(client, "remediation-owner")
    path = PERSONAL + "/imports"
    headers = {**owner, "Idempotency-Key": key()}
    draft = {"filename": "notes.md", "content": "我本周专注学习"}
    first = await client.post(path, headers=headers, json=draft)
    assert first.status_code == 201, first.text
    again = await client.post(path, headers=headers, json=draft)
    assert again.status_code == 201, again.text
    assert first.json()["proposal_ids"] == again.json()["proposal_ids"]
    assert first.json()["proposal_ids"]
    changed = await client.post(path, headers=headers, json={**draft, "create_proposals": False})
    assert changed.status_code == 409, changed.text


async def test_migration_preview_does_not_rebind_existing_key(client, private_desktop):
    owner = await register(client, "remediation-owner")
    path = PERSONAL + "/migrations/preview"
    request = {"request_key": key(), "schema_version": "1.0",
               "payload": {"schema_version": "1.0", "evidence": [{"id": "a", "content": "A"}]}}
    assert (await client.post(path, headers=owner, json=request)).status_code == 201
    request["payload"]["evidence"][0]["content"] = "B"
    assert (await client.post(path, headers=owner, json=request)).status_code == 409


async def test_migration_withdrawal_scrubs_queued_and_committed_copies(client, private_desktop):
    owner = await register(client, "remediation-owner")
    path = PERSONAL + "/migrations"
    secret = "应从迁移副本撤回的测试文字"
    request = {"schema_version": "1.0", "payload": {
        "schema_version": "1.0", "evidence": [{"id": "a", "content": secret}],
    }}
    first = await client.post(
        path + "/preview", headers=owner, json={**request, "request_key": key()}
    )
    concurrent_key = key()
    draft = await client.post(
        path + "/preview", headers=owner, json={**request, "request_key": concurrent_key}
    )
    assert first.status_code == draft.status_code == 201
    committed = await client.post(f"{path}/{first.json()['id']}/commit", headers=owner)
    assert committed.status_code == 200, committed.text
    target = committed.json()["mapping"]["evidence"][0]["target_id"]
    deleted = await client.delete(
        f"{PERSONAL}/records/{target}", headers=owner, params={"revision": 1}
    )
    assert deleted.status_code == 204, deleted.text
    replay = await client.post(
        path + "/preview", headers=owner, json={**request, "request_key": concurrent_key}
    )
    assert replay.status_code == 201 and replay.json()["mapping"]["evidence"][0]["withdrawn"]
    second_commit = await client.post(f"{path}/{draft.json()['id']}/commit", headers=owner)
    assert second_commit.status_code == 200, second_commit.text
    assert second_commit.json()["summary"]["committed_count"] == 0
    assert (await client.post(
        path + "/preview", headers=owner, json={**request, "request_key": key()}
    )).status_code == 409
    archive = await client.get("/api/v1/privacy/remediation-owner/export", headers=owner)
    assert archive.status_code == 200 and secret not in archive.text


async def test_timeline_orders_known_dates_and_hides_withdrawn_records(client, private_desktop):
    owner = await register(client, "remediation-owner")
    other = await register(client, "remediation-other")
    ids = []
    for day in [None, "2026-09-01", "2026-09-02"]:
        result = await client.post(
            PERSONAL + "/records",
            headers={**owner, "Idempotency-Key": key()},
            json={"body": "仅本账户", "event_date": day},
        )
        assert result.status_code == 201, result.text
        ids.append(result.json()["id"])
    first = await client.get(PERSONAL + "/timeline", headers=owner, params={"limit": 1})
    assert first.status_code == 200, first.text
    assert first.json()["items"][0]["id"] == ids[2]
    following = await client.get(PERSONAL + "/timeline", headers=owner, params={
        "after": first.json()["next_cursor"], "kind": "record",
    })
    assert [item["id"] for item in following.json()["items"]] == [ids[1], ids[0]]
    response = await client.get(PERSONAL + "/timeline", headers=other)
    assert response.json()["items"] == []
    deleted = await client.delete(
        f"{PERSONAL}/records/{ids[1]}", headers=owner, params={"revision": 1}
    )
    assert deleted.status_code == 204
    filtered = await client.get(PERSONAL + "/timeline", headers=owner, params={
        "kind": "record", "start": "2026-09-01",
    })
    assert [item["id"] for item in filtered.json()["items"]] == [ids[2]]
