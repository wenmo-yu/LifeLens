"""Third audit B308/Z14: update a claim's purpose without rebuilding the fact."""

from uuid import uuid4

import pytest

from app.core.config import get_settings

CLAIMS = "/api/v1/personal/profile/claims"


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "use-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-b308-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def register(client, user_id):
    result = await client.post(
        "/api/v1/auth/register",
        json={"user_id": user_id, "name": "B308 owner"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


async def test_claim_purpose_can_be_updated_in_place(client, private_desktop):
    owner = await register(client, "use-owner")
    created = await client.post(CLAIMS, headers={**owner, "Idempotency-Key": str(uuid4())}, json={
        "subject_key": "self_report.current_focus", "kind": "self_report",
        "value": {"text": "仅用于个人查看"}, "privacy_scope": "personal",
        "allowed_purposes": ["self"], "source_refs": ["manual:profile"],
    })
    assert created.status_code == 201, created.text
    claim = created.json()
    claim_id = claim["id"]

    updated = await client.patch(f"{CLAIMS}/{claim_id}/use", headers=owner, json={
        "revision": claim["revision"], "privacy_scope": "personal",
        "allowed_purposes": ["self", "planning"],
    })
    assert updated.status_code == 200, updated.text
    assert set(updated.json()["allowed_purposes"]) == {"self", "planning"}
    assert updated.json()["id"] == claim_id  # same fact, not rebuilt

    # CAS: a stale revision is refused.
    stale = await client.patch(f"{CLAIMS}/{claim_id}/use", headers=owner, json={
        "revision": claim["entity_revision"], "allowed_purposes": ["self"],
    })
    assert stale.status_code == 409

    # Sensitive facts may not be widened beyond self.
    widened = await client.patch(f"{CLAIMS}/{claim_id}/use", headers=owner, json={
        "revision": updated.json()["entity_revision"], "privacy_scope": "sensitive",
        "allowed_purposes": ["self", "export"],
    })
    assert widened.status_code in (409, 422)
