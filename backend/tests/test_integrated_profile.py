"""第一轮整体整改 T02：双时间个人档案的确定性回归。"""

from uuid import uuid4

import pytest

from app.core.config import get_settings

CLAIMS = "/api/v1/personal/profile/claims"


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "profile-remediation-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-remediation-profile-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def register(client, user_id):
    result = await client.post(
        "/api/v1/auth/register",
        json={"user_id": user_id, "name": "profile remediation owner"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


def proposal(subject, text, *, valid_from=None, valid_to=None):
    payload = {
        "subject_key": subject,
        "kind": "self_report",
        "value": {"text": text},
        "privacy_scope": "personal",
        "source_refs": ["manual:profile"],
    }
    if valid_from:
        payload["valid_from"] = valid_from
    if valid_to:
        payload["valid_to"] = valid_to
    return payload


async def confirmed(client, headers, payload):
    created = await client.post(
        CLAIMS, headers={**headers, "Idempotency-Key": str(uuid4())}, json=payload
    )
    assert created.status_code == 201, created.text
    claim = created.json()
    decided = await client.post(
        f"{CLAIMS}/{claim['id']}/decision",
        headers=headers,
        json={"revision": claim["revision"], "decision": "confirm"},
    )
    assert decided.status_code == 200, decided.text
    return decided.json()


async def test_r15_spec_keeps_finite_active_and_excludes_future(client, private_desktop):
    """R15/B06：当前说明书包含有结束日的有效值，排除未来开始值。"""
    owner = await register(client, "profile-remediation-owner")
    await confirmed(
        client,
        owner,
        proposal(
            "self_report.current_focus", "当前实习", valid_from="2024-01-01", valid_to="2030-01-01"
        ),
    )
    await confirmed(
        client, owner, proposal("custom.future_plan", "未来目标", valid_from="2030-01-01")
    )
    spec = (await client.get("/api/v1/personal/profile/spec", headers=owner)).json()
    values = {item["value"]["text"] for item in spec["confirmed"]}
    assert "当前实习" in values, "有结束日但仍有效的记录应可见"
    assert "未来目标" not in values, "未来开始的记录不应进入当前说明书"


async def test_r48_context_history_keeps_finite_values(client, private_desktop):
    """R48/B07：历史上下文不能二次过滤掉当时有效的有限期记录。"""
    owner = await register(client, "profile-remediation-owner")
    await confirmed(
        client,
        owner,
        proposal(
            "self_report.current_focus", "历史岗位", valid_from="2024-01-01", valid_to="2025-01-01"
        ),
    )
    context = (
        await client.get(
            "/api/v1/personal/profile/context",
            headers=owner,
            params={"purpose": "self", "valid_at": "2024-06-01"},
        )
    ).json()
    assert any(item["value"]["text"] == "历史岗位" for item in context["claims"])


async def test_r19_multi_value_subject_not_compressed(client, private_desktop):
    """R19/B08：同一 multi key 的多条兴趣都要保留。"""
    owner = await register(client, "profile-remediation-owner")
    for text in ("阅读", "徒步", "摄影"):
        await confirmed(client, owner, proposal("custom.interest_topic", text))
    context = (
        await client.get(
            "/api/v1/personal/profile/context", headers=owner, params={"purpose": "self"}
        )
    ).json()
    values = [
        item["value"]["text"]
        for item in context["claims"]
        if item["subject_key"] == "custom.interest_topic"
    ]
    assert set(values) == {"阅读", "徒步", "摄影"}


async def test_r24_same_request_key_different_payload_conflicts(client, private_desktop):
    """R24/B31：同一幂等键不同内容必须冲突，不能返回旧结果。"""
    owner = await register(client, "profile-remediation-owner")
    request_key = str(uuid4())
    first = await client.post(
        CLAIMS,
        headers={**owner, "Idempotency-Key": request_key},
        json=proposal("custom.choice", "选项 A"),
    )
    assert first.status_code == 201, first.text
    repeat = await client.post(
        CLAIMS,
        headers={**owner, "Idempotency-Key": request_key},
        json=proposal("custom.choice", "选项 A"),
    )
    assert repeat.json() == first.json()
    different = await client.post(
        CLAIMS,
        headers={**owner, "Idempotency-Key": request_key},
        json=proposal("custom.choice", "选项 B"),
    )
    assert different.status_code == 409


async def test_r21_oversized_first_record_stays_within_budget(client, private_desktop):
    """R21/B09：10KB 首条记录不能越过字符预算。"""
    owner = await register(client, "profile-remediation-owner")
    await confirmed(
        client,
        owner,
        proposal(
            "custom.huge",
            "长文本" * 3000,
        ),
    )
    context = (
        await client.get(
            "/api/v1/personal/profile/context",
            headers=owner,
            params={"purpose": "self", "budget_chars": 200},
        )
    ).json()
    assert context["claims"], "应返回可审计的安全摘要而不是空结果"
    assert context["manifest"]["partial_claim_ids"], "应标记内容不完整"
    for item in context["claims"]:
        cost = len(item["excerpt"]) + len(str(item["value"])) + 160
        assert cost <= 200, "单条记录不能突破预算"


async def test_r16_supersede_does_not_extend_ended_interval(client, private_desktop):
    """R16/B10：新值不能延长已结束的旧区间。"""
    owner = await register(client, "profile-remediation-owner")
    old = await confirmed(
        client,
        owner,
        proposal(
            "self_report.current_focus", "旧岗位", valid_from="2024-01-01", valid_to="2024-06-01"
        ),
    )
    await confirmed(
        client, owner, proposal("self_report.current_focus", "新岗位", valid_from="2026-01-01")
    )
    revisions = (
        await client.get(
            "/api/v1/personal/profile/claims",
            headers=owner,
            params={"valid_at": "2024-03-01"},
        )
    ).json()
    old_values = [item for item in revisions if item["id"] == old["id"]]
    assert old_values, "旧历史记录仍应存在"
    assert all(item["valid_to"] == "2024-06-01" for item in old_values), "旧区间不能被延长"
