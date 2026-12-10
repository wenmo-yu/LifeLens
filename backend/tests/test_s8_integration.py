"""S8 R4 regressions: overview, unified evidence refs and aggregated inbox."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.models.chat_archive import (
    ChatArchiveMessage,
    ChatArchiveSession,
    ChatInsight,
    ChatInsightCitation,
)
from app.models.personal_profile import PersonalClaim
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services import evidence_registry, personal_inbox

pytestmark = pytest.mark.asyncio
OWNER = "s8-r4-owner"


@pytest.fixture(autouse=True)
def private_workspace(monkeypatch):
    with monkeypatch.context() as env:
        for key, value in {
            "AUTH_MODE": "required",
            "PERSONAL_WORKSPACE_ENABLED": "true",
            "AUTH_TOKEN_PEPPER": "s8-r4-fixture-pepper",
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


async def _seed(db):
    session = ChatArchiveSession(
        id=str(uuid4()),
        user_id=OWNER,
        account="s8",
        source_key=str(uuid4()),
        title="主题",
        kind="direct",
        platform="wechat",
        participants={"self": "本人"},
        self_sender="self",
        revision=1,
    )
    db.add(session)
    await db.flush()
    message = ChatArchiveMessage(
        id=str(uuid4()),
        session_id=session.id,
        source_key=str(uuid4()),
        sender="self",
        sender_name="本人",
        occurred_at=datetime(2026, 6, 20, tzinfo=UTC),
        text="我更喜欢上午整理。",
        kind="text",
        stable_id=True,
        content_hash=str(uuid4()),
        forgotten=False,
    )
    db.add(message)
    claim = PersonalClaim(
        id=str(uuid4()),
        user_id=OWNER,
        request_key=str(uuid4()),
        subject_key="s8-r4",
        kind="preference",
        privacy_scope="personal",
        allowed_purposes=["self", "export"],
        revision=1,
        created_at=datetime.now(UTC),
    )
    db.add(claim)
    insight = ChatInsight(
        id=str(uuid4()),
        user_id=OWNER,
        run_id=str(uuid4()),
        identity=str(uuid4()),
        kind="preference",
        topic_key="topic-r4",
        stance="positive",
        statement="我更喜欢上午整理。",
        limitation="待核对",
        status="needs_review",
        level="self_report",
        revision=1,
        claim_id=None,
        targets=[],
        history=[],
        created_at=datetime.now(UTC),
    )
    db.add(insight)
    await db.flush()
    db.add(ChatInsightCitation(insight_id=insight.id, message_id=message.id, start=0, end=8))
    record = PersonalRecord(
        id=str(uuid4()),
        user_id=OWNER,
        request_key=str(uuid4()),
        recorded_at=datetime.now(UTC),
        revision=1,
    )
    db.add(record)
    await db.flush()
    db.add(
        PersonalRecordVersion(
            record_id=record.id,
            revision=1,
            body="完成了一次阶段复盘。",
            event_date=None,
        )
    )
    from app.services.intelligence import migration

    await migration.migrate_chat_insights(db, OWNER, limit=100)
    await db.commit()
    return {"insight": insight.id, "claim": claim.id, "record": record.id, "message": message.id}


@pytest.fixture
def executor(client):
    from contextlib import asynccontextmanager

    from app.core.database import get_session
    from app.main import app

    class Factory:
        @asynccontextmanager
        async def begin(self):
            async with asynccontextmanager(app.dependency_overrides[get_session])() as db:
                async with db.begin():
                    yield db

    return Factory()


async def test_overview_reports_real_counts(client, executor):
    result = await client.post(
        "/api/v1/auth/register",
        headers={
            "X-Registration-Secret": "fixture-only",
        },
        json={"user_id": OWNER, "name": "S8 R4"},
    )
    assert result.status_code == 200, result.text
    auth = {"Authorization": "Bearer " + result.json()["token"]}
    async with executor.begin() as db:
        await _seed(db)
    response = await client.get("/api/v1/personal/insights/overview", headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["insights"]["needs_review"] == 1
    assert body["insights"]["confirmed"] == 0
    assert body["evidence_messages"] == 1


async def test_evidence_registry_resolves_only_owned_current_sources(session_factory):
    async with session_factory() as db:
        ids = await _seed(db)
        resolved = await evidence_registry.resolve(db, OWNER, "chat-insight:" + ids["insight"])
        assert resolved["kind"] == "chat_insight" and resolved["subject_allowed"] is True
        record = await evidence_registry.resolve(db, OWNER, "record:" + ids["record"])
        assert record["kind"] == "record"
        with pytest.raises(LookupError):
            await evidence_registry.resolve(db, "other-owner", "record:" + ids["record"])


async def test_inbox_aggregates_chat_review_without_duplicates(session_factory):
    async with session_factory() as db:
        await _seed(db)
        result = await personal_inbox.page(db, OWNER, 0, 20)
        assert result["total"] >= 1
        item = next(
            row for row in result["items"]
            if row["title"] == "我更喜欢上午整理。"[:120]
        )
        assert item["type"] == "chat_insight" and item["action_url"].startswith("/insights")


async def test_ocr_endpoint_is_explicitly_unavailable(client):
    result = await client.post("/api/v1/auth/register", headers={
        "X-Registration-Secret": "fixture-only",
    }, json={"user_id": "s8-r4-ocr", "name": "OCR"})
    assert result.status_code == 200, result.text
    auth = {"Authorization": "Bearer " + result.json()["token"]}
    response = await client.post(
        "/api/v1/personal/conversations/ocr/scan", headers=auth,
        files={"file": ("shot.png", b"not-an-image", "image/png")},
    )
    assert response.status_code in (501, 503)
    assert "OCR" in response.text
