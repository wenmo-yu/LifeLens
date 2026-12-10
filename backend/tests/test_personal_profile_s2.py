import base64
import io
import json
import zipfile
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core.config import get_settings

CLAIMS = "/api/v1/personal/profile/claims"
IMPORTS = "/api/v1/personal/imports"


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "profile-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-s2-profile-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def register(client, user_id):
    result = await client.post(
        "/api/v1/auth/register",
        json={"user_id": user_id, "name": "S2 test owner"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


def proposal(subject="self_report.current_focus", value=None, valid_from=None, privacy="personal"):
    payload = {
        "subject_key": subject,
        "kind": "self_report",
        "value": value or {"text": "目前专注于时序档案"},
        "privacy_scope": privacy,
        "source_refs": ["manual:profile"],
    }
    if valid_from:
        payload["valid_from"] = valid_from
    return payload


def utc(text: str) -> str:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC).isoformat()


async def test_claims_bitemporal_ownership_and_context(client, private_desktop):
    owner = await register(client, "profile-owner")
    other = await register(client, "other-profile-owner")
    key = str(uuid4())
    created = await client.post(
        CLAIMS, headers={**owner, "Idempotency-Key": key},
        json=proposal(valid_from="2026-01-01"),
    )
    assert created.status_code == 201, created.text
    claim = created.json()
    assert claim["approval_status"] == "proposed"
    repeat = await client.post(
        CLAIMS, headers={**owner, "Idempotency-Key": key},
        json=proposal(valid_from="2026-01-01"),
    )
    assert repeat.json() == claim
    assert (await client.post(
        CLAIMS, headers={**owner, "Idempotency-Key": str(uuid4())},
        json=proposal(subject="unknown.key"),
    )).status_code == 409
    assert (await client.post(
        CLAIMS, headers={**owner, "Idempotency-Key": str(uuid4())},
        json={**proposal(), "user_id": "other-profile-owner"},
    )).status_code == 422
    assert (await client.get(CLAIMS, headers=other)).json() == []

    first_confirm = await client.post(
        f"{CLAIMS}/{claim['id']}/decision", headers=owner,
        json={"revision": 1, "decision": "confirm"},
    )
    assert first_confirm.status_code == 200, first_confirm.text
    first_known_at = first_confirm.json()["known_from"]
    assert first_confirm.json()["approval_status"] == "confirmed"
    assert (await client.post(
        f"{CLAIMS}/{claim['id']}/decision", headers=owner,
        json={"revision": 1, "decision": "confirm"},
    )).status_code == 409

    second = (await client.post(
        CLAIMS, headers={**owner, "Idempotency-Key": str(uuid4())},
        json=proposal(value={"text": "现在转向计划与复盘"}, valid_from="2026-06-01"),
    )).json()
    second_confirm = await client.post(
        f"{CLAIMS}/{second['id']}/decision", headers=owner,
        json={"revision": 1, "decision": "confirm"},
    )
    assert second_confirm.status_code == 200

    as_known = (await client.get(
        CLAIMS, headers=owner, params={"known_at": utc(first_known_at)}
    )).json()
    assert [item["id"] for item in as_known] == [claim["id"]]
    historical = (await client.get(
        CLAIMS, headers=owner, params={"valid_at": "2026-03-01"}
    )).json()
    assert [item["value"]["text"] for item in historical] == ["目前专注于时序档案"]
    current = (await client.get(CLAIMS, headers=owner)).json()
    assert {item["value"]["text"] for item in current} == {"现在转向计划与复盘"}

    unknown = await client.post(
        CLAIMS, headers={**owner, "Idempotency-Key": str(uuid4())},
        json=proposal(subject="reflection.note", value={"text": "起始日期未知的自述"}),
    )
    confirmed_unknown = await client.post(
        f"{CLAIMS}/{unknown.json()['id']}/decision", headers=owner,
        json={"revision": 1, "decision": "confirm"},
    )
    assert confirmed_unknown.status_code == 200
    spec = (await client.get("/api/v1/personal/profile/spec", headers=owner)).json()
    assert spec["source_count"] >= 1
    assert any(item["id"] == unknown.json()["id"] for item in spec["unknown_start"])
    assert (await client.get(
        CLAIMS, headers=owner, params={"valid_at": "2026-03-01"}
    )).json() == historical

    sensitive = (await client.post(
        CLAIMS, headers={**owner, "Idempotency-Key": str(uuid4())},
        json=proposal(subject="reflection.note", value={"text": "私密反思"}, privacy="sensitive"),
    )).json()
    await client.post(
        f"{CLAIMS}/{sensitive['id']}/decision", headers=owner,
        json={"revision": 1, "decision": "confirm"},
    )
    context = (await client.get(
        "/api/v1/personal/profile/context", headers=owner, params={"purpose": "planning"}
    )).json()
    assert context["policy_version"] == "s2-context-2"
    assert context["purpose"] == "planning" and context["excluded_count"] >= 1
    assert all(item["privacy_scope"] == "personal" for item in context["claims"])
    assert context["manifest"]["claim_ids"] == [item["id"] for item in context["claims"]]
    assert (await client.get(
        "/api/v1/personal/profile/context", headers=owner, params={"purpose": "unknown"}
    )).status_code == 422

    rejected = (await client.post(
        CLAIMS, headers={**owner, "Idempotency-Key": str(uuid4())}, json=proposal()
    )).json()
    assert (await client.post(
        f"{CLAIMS}/{rejected['id']}/decision", headers=owner,
        json={"revision": 1, "decision": "reject"},
    )).status_code == 200

    current = (await client.get(f"{CLAIMS}/{claim['id']}", headers=owner)).json()
    current_revision = current["revision"]
    assert (await client.delete(
        f"{CLAIMS}/{claim['id']}", headers=owner, params={"revision": current_revision}
    )).status_code == 204
    assert (await client.get(f"{CLAIMS}/{claim['id']}", headers=owner)).status_code == 404
    assert not any(
        item["id"] == claim["id"] for item in (await client.get(CLAIMS, headers=owner)).json()
    )


def chat_export() -> dict:
    created = 1760000000.0
    return {
        "conversations": [{
            "id": "conv-1",
            "title": "S2 合成会话",
            "current_node": "m2",
            "mapping": {
                "m1": {
                    "id": "m1", "parent": None, "children": ["m2", "m3"],
                    "message": {
                        "author": {"role": "user"},
                        "content": {
                            "parts": ["我在考虑转做 AI 产品，密钥 sk-abcdefghijklmnopqrstuvwx"]
                        },
                        "create_time": created,
                    },
                },
                "m2": {
                    "id": "m2", "parent": "m1", "children": [],
                    "message": {
                        "author": {"role": "assistant"},
                        "content": {"parts": ["你也许适合做产品经理"]},
                        "create_time": created + 10,
                    },
                },
                "m3": {
                    "id": "m3", "parent": "m1", "children": [],
                    "message": {
                        "author": {"role": "assistant"},
                        "content": {"parts": ["另一种被放弃的回复"]},
                        "create_time": created + 20,
                    },
                },
            },
        }]
    }


async def test_import_preview_commit_branches_and_withdrawal(client, private_desktop):
    owner = await register(client, "profile-owner")
    other = await register(client, "other-profile-owner")
    payload = {"filename": "conversations.json", "content": json.dumps(chat_export())}
    preview = await client.post(
        f"{IMPORTS}/preview", headers=owner, json=payload
    )
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result["format"] == "chat" and result["conversation_count"] == 1
    assert result["message_count"] == 3 and result["user_count"] == 1
    assert set(result["branches"]) == {"current", "alternate"}
    assert result["roles"] == ["assistant", "user"]
    assert "sk-" not in result["messages"][0]["excerpt"]
    assert "已隐藏凭据" in result["messages"][0]["excerpt"]
    assert (await client.post(f"{IMPORTS}/preview", headers=other, json=payload)).status_code == 200

    key = str(uuid4())
    commit = await client.post(
        IMPORTS, headers={**owner, "Idempotency-Key": key}, json=payload
    )
    assert commit.status_code == 201, commit.text
    committed = commit.json()
    assert committed["saved_messages"] == 3
    assert committed["proposals_created"] == 1
    batch_id = committed["batch"]["id"]
    # M1: import proposals are authoritative Findings, not proposed Claims.
    findings_url = "/api/v1/personal/intelligence/findings?status=needs_review"
    proposals = (await client.get(findings_url, headers=owner)).json()
    assert len(proposals) == 1
    assert "AI 产品" in proposals[0]["statement"]
    assert (await client.get(CLAIMS, headers=owner)).json() == []
    assert (await client.get(IMPORTS, headers=other)).json() == []

    repeat = (await client.post(
        IMPORTS, headers={**owner, "Idempotency-Key": key}, json=payload
    )).json()
    assert repeat["saved_messages"] == 0 and repeat["proposals_created"] == 1
    assert len((await client.get(findings_url, headers=owner)).json()) == 1
    assert (await client.post(
        IMPORTS, headers={**owner, "Idempotency-Key": str(uuid4())},
        json={**payload, "content": "{}"},
    )).status_code == 409

    assert (await client.delete(f"{IMPORTS}/{batch_id}", headers=owner)).status_code == 204
    assert (await client.get(IMPORTS, headers=owner)).json() == []
    assert (await client.get(findings_url, headers=owner)).json() == []


async def test_safe_zip_and_markdown_sources(client, private_desktop):
    owner = await register(client, "profile-owner")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("conversations.json", json.dumps(chat_export()))
    good = {
        "filename": "export.zip",
        "encoding": "base64",
        "content": base64.b64encode(buffer.getvalue()).decode(),
    }
    result = await client.post(f"{IMPORTS}/preview", headers=owner, json=good)
    assert result.status_code == 200, result.text
    assert result.json()["format"] == "zip"

    unsafe = io.BytesIO()
    with zipfile.ZipFile(unsafe, "w") as archive:
        archive.writestr("../conversations.json", json.dumps(chat_export()))
    bad = {
        "filename": "bad.zip",
        "encoding": "base64",
        "content": base64.b64encode(unsafe.getvalue()).decode(),
    }
    assert (await client.post(f"{IMPORTS}/preview", headers=owner, json=bad)).status_code == 409

    markdown = await client.post(
        f"{IMPORTS}/preview", headers=owner,
        json={
            "filename": "notes.md",
            "content": "用户：我在准备一次周复盘\n助手：可以列出实际行动",
        },
    )
    assert markdown.status_code == 200
    data = markdown.json()
    assert data["format"] == "markdown" and data["user_count"] == 1
    assert [item["role"] for item in data["messages"]] == ["user", "assistant"]


async def test_context_budget_and_cursor(client, private_desktop):
    owner = await register(client, "profile-owner")
    created_ids = []
    for index in range(4):
        created = await client.post(
            CLAIMS, headers={**owner, "Idempotency-Key": str(uuid4())},
            json=proposal(
                subject=f"custom.topic{index}",
                value={"text": f"第 {index} 项长期约束。" * 12},
                valid_from="2026-01-01",
            ),
        )
        assert created.status_code == 201, created.text
        claim_id = created.json()["id"]
        created_ids.append(claim_id)
        confirmed = await client.post(
            f"{CLAIMS}/{claim_id}/decision", headers=owner,
            json={"revision": 1, "decision": "confirm"},
        )
        assert confirmed.status_code == 200, confirmed.text

    params = {"purpose": "planning", "budget_chars": 420}
    first = (await client.get(
        "/api/v1/personal/profile/context", headers=owner, params=params
    )).json()
    assert first["budget_chars"] == 420
    assert first["truncated"] is True and first["cursor"]
    assert first["manifest"]["total_matched"] == 4
    assert all(item["valid_from"] == "2026-01-01" for item in first["claims"])

    seen = {item["id"] for item in first["claims"]}
    refs = set(first["manifest"]["source_refs"])
    pages = [first]
    cursor = first["cursor"]
    while cursor:
        page = (await client.get(
            "/api/v1/personal/profile/context", headers=owner,
            params={**params, "cursor": cursor},
        )).json()
        pages.append(page)
        seen.update(item["id"] for item in page["claims"])
        refs.update(page["manifest"]["source_refs"])
        cursor = page["cursor"]
    assert set(created_ids) <= seen
    assert all(
        item["privacy_scope"] == "personal"
        for page in pages for item in page["claims"]
    )
    assert "manual:profile" in refs

    bad_cursor = await client.get(
        "/api/v1/personal/profile/context", headers=owner,
        params={**params, "cursor": str(uuid4())},
    )
    assert bad_cursor.status_code == 409
