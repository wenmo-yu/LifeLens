import asyncio
import json
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest

from app.core.config import get_settings
from app.services import personal_decision_model as decision_model
from app.services import personal_planning as planning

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
