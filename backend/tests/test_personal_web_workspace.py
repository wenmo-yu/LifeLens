"""Web 自托管账号访问个人工作区的权限与入口回归。"""

import pytest

from app.core.config import get_settings

WEB_ENDPOINTS = [
    "/api/v1/personal/records",
    "/api/v1/personal/weeks/2026-12-07",
    "/api/v1/personal/imports",
    "/api/v1/personal/profile/claims",
    "/api/v1/personal/goals",
    "/api/v1/personal/reviews",
    "/api/v1/personal/artifacts",
]


@pytest.fixture
def web_personal(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("PERSONAL_WORKSPACE_ENABLED", "true")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-web-personal-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def register(client, user_id):
    result = await client.post(
        "/api/v1/auth/register",
        json={"user_id": user_id, "name": "Web personal owner"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


async def test_web_account_reaches_personal_workspace(client, web_personal):
    owner = await register(client, "web-personal-owner")
    for path in WEB_ENDPOINTS:
        response = await client.get(path, headers=owner)
        assert response.status_code == 200, f"{path}: {response.text}"

    other = await register(client, "web-personal-other")
    assert (await client.get("/api/v1/personal/records", headers=other)).json() == []


async def test_web_personal_workspace_can_be_disabled(client, monkeypatch, web_personal):
    owner = await register(client, "web-personal-disabled")
    with monkeypatch.context() as env:
        env.setenv("PERSONAL_WORKSPACE_ENABLED", "false")
        get_settings.cache_clear()
        assert (await client.get("/api/v1/personal/records", headers=owner)).status_code == 404
    get_settings.cache_clear()
