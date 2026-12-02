from uuid import uuid4

import pytest

from app.core.config import get_settings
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
