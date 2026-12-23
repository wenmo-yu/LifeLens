"""M1 J1 API journey: real records -> L0 finding -> confirmation -> claim."""

from __future__ import annotations

import hashlib
from uuid import uuid4

import pytest
from test_chat_archive_s7 import owner

from app.core.config import get_settings

pytestmark = pytest.mark.asyncio

ROOT = "/api/v1/personal/intelligence"


@pytest.fixture(autouse=True)
def private_workspace(monkeypatch):
    with monkeypatch.context() as env:
        for key, value in {
            "AUTH_MODE": "required",
            "PERSONAL_WORKSPACE_ENABLED": "true",
            "AUTH_TOKEN_PEPPER": "synthetic-archive-fixture-pepper",
            "AUTH_REGISTRATION_SECRET": "fixture-only",
            "AUTH_REGISTRATION_ENABLED": "true",
            "AI_PROVIDER": "local",
            "AI_BASE_URL": "http://127.0.0.1:9/v1",
            "AI_MODEL": "synthetic-fixture",
        }.items():
            env.setenv(key, value)
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def test_j1_http_l0_finding_to_claim(client):
    auth = await owner(client, "m1-api-owner")

    # 1. Create a self-note record through the production API.
    text = "我比较喜欢上午集中学习。"
    created = await client.post(
        "/api/v1/personal/records",
        headers={**auth, "Idempotency-Key": str(uuid4())},
        json={"body": text, "source_note": "self_note"},
    )
    assert created.status_code == 201, created.text
    record = created.json()
    span_hash = hashlib.sha256(text.encode()).hexdigest()

    # 2. Create an L0 finding from the exact source span.
    finding = await client.post(
        ROOT + "/findings/manual",
        headers=auth,
        json={
            "request_key": "l0-manual-1",
            "refs": [{
                "kind": "record", "source_id": record["id"],
                "source_version": "1", "span_start": 0, "span_end": len(text),
                "span_hash": span_hash, "subject": "self", "role": "support",
            }],
            "statement": "用户偏好上午学习",
            "category": "preference", "modality": "assertion",
        },
    )
    assert finding.status_code == 201, finding.text
    item = finding.json()
    assert item["status"] == "needs_review"
    assert item["citations"][0]["source_kind"] == "record"

    # 3. Capabilities reflect the real runtime levels: L0/L1 available, L2 gated.
    caps = (await client.get(ROOT + "/capabilities", headers=auth)).json()
    levels = {item["level"]: item["available"] for item in caps}
    assert levels["L0"] is True and levels["L1"] is True
    assert levels["L2"] is False  # no qualifying report
    assert levels["L3"] is False

    # 4. Confirm the finding; a Claim fragment is created.
    decision = await client.post(
        ROOT + f"/findings/{item['id']}/decision",
        headers=auth,
        json={
            "request_key": "l0-confirm-1",
            "expected_finding_revision": item["revision"],
            "expected_statement_hash": item["statement_hash"],
            "decision": "confirm",
            "approved_statement": "我更适合上午集中学习。",
            "applicability": "current", "purposes": ["self"],
        },
    )
    assert decision.status_code == 200, decision.text
    result = decision.json()
    assert result["status"] == "confirmed" and result["claim_id"]

    # 5. The confirmed claim appears in the profile.
    claims = (await client.get("/api/v1/personal/profile/claims", headers=auth)).json()
    assert any(claim["id"] == result["claim_id"] for claim in claims)

    # 6. Replay is idempotent.
    replay = await client.post(
        ROOT + f"/findings/{item['id']}/decision",
        headers=auth,
        json={
            "request_key": "l0-confirm-1",
            "expected_finding_revision": item["revision"],
            "expected_statement_hash": item["statement_hash"],
            "decision": "confirm",
            "approved_statement": "我更适合上午集中学习。",
            "applicability": "current", "purposes": ["self"],
        },
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["replayed"] is True


async def test_j1_http_forged_span_denied(client):
    auth = await owner(client, "m1-api-owner-2")
    created = await client.post(
        "/api/v1/personal/records",
        headers={**auth, "Idempotency-Key": str(uuid4())},
        json={"body": "私人记录内容。", "source_note": "self_note"},
    )
    record = created.json()
    finding = await client.post(
        ROOT + "/findings/manual",
        headers=auth,
        json={
            "request_key": "l0-forged",
            "refs": [{
                "kind": "record", "source_id": record["id"],
                "source_version": "1", "span_start": 0, "span_end": 4,
                "span_hash": "0" * 64, "subject": "self",
            }],
            "statement": "伪造证据", "category": "fact",
        },
    )
    assert finding.status_code == 409, finding.text


async def test_get_jobs_list_is_owner_scoped_and_openapi_is_valid(client):
    """GET /personal/intelligence/jobs backs the insights task panel without leaking owners."""
    spec = await client.get("/openapi.json")
    assert spec.status_code == 200, spec.text
    assert "get" in spec.json()["paths"][ROOT + "/jobs"]

    owner_a = await owner(client, "jobs-list-owner-a")
    owner_b = await owner(client, "jobs-list-owner-b")
    text = "我喜欢把上午留给需要专注的工作。"
    created = await client.post(
        "/api/v1/personal/records",
        headers={**owner_a, "Idempotency-Key": str(uuid4())},
        json={"body": text, "source_note": "self_note"},
    )
    assert created.status_code == 201, created.text
    record = created.json()
    ref = {
        "kind": "record", "source_id": record["id"], "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": hashlib.sha256(text.encode()).hexdigest(),
        "subject": "self", "role": "support",
    }
    preview = await client.post(
        ROOT + "/jobs/preview", headers=owner_a,
        json={"refs": [ref], "level": "L1", "purpose": "self", "mode": "quick", "budget": 4000},
    )
    assert preview.status_code == 200, preview.text
    authorized = await client.post(
        ROOT + "/jobs", headers=owner_a,
        json={
            "request_key": str(uuid4()), "fingerprint": preview.json()["fingerprint"],
            "refs": [ref], "level": "L1", "purpose": "self", "mode": "quick", "budget": 4000,
        },
    )
    assert authorized.status_code == 201, authorized.text
    job_id = authorized.json()["id"]

    first = await client.get(ROOT + "/jobs", headers=owner_a)
    assert first.status_code == 200, first.text
    assert "no-store" in first.headers.get("cache-control", "")
    assert [item["id"] for item in first.json()] == [job_id]
    assert first.json()[0]["budget"] == 4000

    second = await client.get(ROOT + "/jobs", headers=owner_b)
    assert second.status_code == 200, second.text
    assert second.json() == []
