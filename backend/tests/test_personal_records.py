import asyncio
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.migration_runner import run_migrations
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.runtime.store import read_scope
from app.schemas.personal_record import RecordInput, RecordUpdate
from app.services import personal_record as records

RECORDS = "/api/v1/personal/records"


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "record-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-personal-record-test-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def register(client, user_id):
    result = await client.post(
        "/api/v1/auth/register",
        json={"user_id": user_id, "name": "Test owner"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


async def test_records_are_disabled_outside_private_desktop(client):
    assert (await client.get(RECORDS)).status_code == 404


async def test_record_revisions_ownership_and_privacy(client, private_desktop):
    owner = await register(client, "record-owner")
    other = await register(client, "another-record-owner")
    read_only = await client.post(
        "/api/v1/auth/tokens",
        headers=owner,
        json={
            "user_id": "record-owner",
            "name": "Reader",
            "scopes": ["read"],
        },
    )
    reader = {"Authorization": "Bearer " + read_only.json()["token"]}
    key = {**owner, "Idempotency-Key": str(uuid4())}
    assert (await client.get(RECORDS)).status_code == 401
    assert (
        await client.post(RECORDS, headers={**key, **reader}, json={"body": "x"})
    ).status_code == 403

    for payload in (
        {"body": "   "},
        {"body": "x", "event_date": 0},
        {"body": "x", "event_date": "2026-02-30"},
        {"body": "x", "user_id": "another-record-owner"},
    ):
        assert (await client.post(RECORDS, headers=key, json=payload)).status_code == 422

    payload = {"body": "第一版的测试文本", "event_date": "2026-11-28"}
    created = await client.post(RECORDS, headers=key, json=payload)
    assert created.status_code == 201, created.text
    assert created.headers["Cache-Control"] == "no-store"
    original = created.json()
    assert original["event_date"] == "2026-11-28" and original["recorded_at"].endswith("Z")
    url = f"{RECORDS}/{original['id']}"
    not_found = await client.get(url, headers=other)
    unknown = await client.get(f"{RECORDS}/{uuid4()}", headers=other)
    assert not_found.status_code == unknown.status_code == 404
    assert not_found.json() == unknown.json()
    assert (await client.get(RECORDS, headers=other)).json() == []

    edited = await client.put(url, headers=owner, json={"body": "修订版", "revision": 1})
    assert edited.status_code == 200, edited.text
    assert edited.json()["event_date"] is None and edited.json()["revision"] == 2
    assert (await client.get(url, headers=reader, params={"revision": 1})).json() == original
    assert (await client.post(RECORDS, headers=key, json=payload)).json() == original
    assert (await client.post(RECORDS, headers=key, json={"body": "不同文本"})).status_code == 409
    assert (
        await client.put(url, headers=owner, json={"body": "过期", "revision": 1})
    ).status_code == 409

    own_export = f"{RECORDS}/export"
    selected = [{"id": original["id"], "revision": 2}]
    await client.post(
        RECORDS,
        headers={**owner, "Idempotency-Key": str(uuid4())},
        json={"body": "未选中的测试记录"},
    )
    exported = await client.post(
        own_export, headers=owner, json={"items": selected, "format": "json"}
    )
    assert exported.status_code == 200, exported.text
    assert exported.json()["records"] == [edited.json()]
    markdown = await client.post(
        own_export, headers=owner, json={"items": selected, "format": "md"}
    )
    assert markdown.status_code == 200 and "修订版" in markdown.text
    assert "未选中的测试记录" not in markdown.text
    assert (
        await client.post(own_export, headers=reader, json={"items": selected, "format": "json"})
    ).status_code == 403
    assert (
        await client.post(
            own_export,
            headers=owner,
            json={
                "items": [{"id": original["id"], "revision": 1}],
                "format": "json",
            },
        )
    ).status_code == 409
    assert (await client.delete(url, headers=owner, params={"revision": 1})).status_code == 409
    assert (await client.delete(url, headers=owner, params={"revision": 2})).status_code == 204
    assert (await client.get(url, headers=owner, params={"revision": 1})).status_code == 404
    assert (await client.post(RECORDS, headers=key, json=payload)).status_code == 404
    assert (
        await client.post(own_export, headers=owner, json={"items": selected, "format": "json"})
    ).status_code == 404
    archive = await client.get("/api/v1/privacy/record-owner/export", headers=owner)
    assert archive.status_code == 200
    assert [row["body"] for row in archive.json()["personal_record_history"]] == [
        "未选中的测试记录"
    ]

    removed = await client.delete("/api/v1/privacy/record-owner", headers=owner)
    assert removed.status_code == 200 and removed.json()["deleted"]
    assert (await client.get(RECORDS, headers=owner)).status_code == 401


def test_preserves_inherited_database_during_migration(tmp_path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'inherited.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "a6b5f4c9d321")

    async def visit(sql, statement):
        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                await connection.execute(text(sql))
                return (await connection.execute(text(statement))).scalar_one()
        finally:
            await engine.dispose()

    seed = "INSERT INTO run_scopes (user_id, key, generation) VALUES ('existing', 'input', 7)"
    existing = "SELECT generation FROM run_scopes WHERE user_id='existing' AND key='input'"
    assert asyncio.run(visit(seed, existing)) == 7
    run_migrations(url, backup_before_upgrade=True)
    assert asyncio.run(visit("SELECT 1", existing)) == 7


async def test_sqlite_retry_and_concurrent_edit_are_atomic(tmp_path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'concurrency.db').as_posix()}"
    await asyncio.to_thread(run_migrations, url)
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    owner, key = "fixture-owner", str(uuid4())
    form = RecordInput(body="original")
    try:
        async with factory() as session:
            await records.create_record(session, owner, key, form)
            await session.rollback()

        async def save():
            async with factory.begin() as session:
                return await records.create_record(session, owner, key, form)

        first, second = await asyncio.gather(save(), save())
        assert first == second

        async def edit(body):
            async with factory.begin() as session:
                return await records.edit_record(
                    session, owner, str(first.id), RecordUpdate(body=body, revision=1)
                )

        results = await asyncio.gather(
            edit("revision A"), edit("revision B"), return_exceptions=True
        )
        assert sum(isinstance(result, records.RecordConflict) for result in results) == 1
        async with factory.begin() as session:
            assert await session.scalar(select(func.count()).select_from(PersonalRecord)) == 1
            assert (
                await session.scalar(select(func.count()).select_from(PersonalRecordVersion)) == 2
            )
            await records.forget_record(session, owner, str(first.id), 2)
        async with factory.begin() as session:
            assert (
                await session.scalar(select(func.count()).select_from(PersonalRecordVersion)) == 0
            )
            assert await read_scope(session, owner, records.PERSONAL_RECORD_DELETION) == 1
            await records.purge_records(session, owner)
            assert await session.scalar(select(func.count()).select_from(PersonalRecord)) == 0
    finally:
        await engine.dispose()


async def test_week_keeps_actuals_revisions_and_sources(client, private_desktop):
    owner = await register(client, "record-owner")
    another = await register(client, "other")
    response = await client.post(
        RECORDS,
        headers={**owner, "Idempotency-Key": str(uuid4())},
        json={"body": "原始日记中的时间依据"},
    )
    source_id = response.json()["id"]
    path = "/api/v1/personal/weeks/2026-11-23"

    async def edit(suffix, payload, *, method="put"):
        response = await getattr(client, method)(path + suffix, headers=owner, json=payload)
        assert response.status_code == 200, response.text
        return response.json()

    empty = (await client.get(path, headers=owner)).json()
    assert empty["capacity_minutes"] is None and empty["revision"] == 0
    inputs = {
        "time_zone": "Asia/Shanghai",
        "goal": "完成学习与实践",
        "source_record_id": source_id,
        "capacity_minutes": 480,
    }
    capacity = await edit("/capacity", {**inputs, "revision": 0})
    plan = await edit(
        "/plan",
        {
            "revision": capacity["revision"],
            "actions": [
                {"title": "学习", "planned_minutes": 120},
                {"title": "项目", "planned_minutes": 240},
            ],
        },
    )
    saved = {
        "request_key": str(uuid4()),
        "action_id": plan["actions"][0]["id"],
        "occurred_on": "2026-11-25",
        "actual_minutes": 90,
        "completed": True,
        "outcome": "完成章节",
        "revision": plan["revision"],
    }
    actual = await edit("/actual", saved, method="post")
    assert (await edit("/actual", saved, method="post")) == actual
    tightened = await edit(
        "/capacity", {**inputs, "capacity_minutes": 240, "revision": actual["revision"]}
    )
    assert tightened["needs_replan"]
    assert (tightened["spent_minutes"], tightened["available_minutes"]) == (90, -90)
    assert (
        await client.put(
            path + "/plan",
            headers=owner,
            json={
                "revision": tightened["revision"],
                "actions": [
                    {"id": plan["actions"][1]["id"], "title": "项目", "planned_minutes": 120}
                ],
            },
        )
    ).status_code == 409
    adjusted = await edit(
        "/plan",
        {
            "revision": tightened["revision"],
            "actions": [
                {"id": plan["actions"][0]["id"], "title": "学习", "planned_minutes": 120},
                {"id": plan["actions"][1]["id"], "title": "项目", "planned_minutes": 120},
            ],
        },
    )
    assert adjusted["available_minutes"] == 30 and adjusted["spent_minutes"] == 90
    assert adjusted["actions"][0]["completed"] and adjusted["logs"] == actual["logs"]
    history = (await client.get(path, params={"revision": plan["revision"]}, headers=owner)).json()
    assert history["capacity_minutes"] == 480 and history["actions"][1]["planned_minutes"] == 240
    assert history["logs"] == []
    assert (await client.get(path, headers=another)).json()["capacity_minutes"] is None
    drafted = await edit(
        "/adjustment", {"revision": adjusted["revision"], "goal": "留出机动时间"}, method="post"
    )
    assert drafted["week_start"] == "2026-11-30" and drafted["draft_goal"] == "留出机动时间"
    again = await client.get("/api/v1/personal/weeks/2026-11-30", headers=owner)
    assert again.json() == drafted
    removed = await client.delete(f"{RECORDS}/{source_id}", headers=owner, params={"revision": 1})
    assert removed.status_code == 204
    retained = (await client.get(path, headers=owner)).json()
    assert retained["source_record"] is None and retained["capacity_minutes"] == 240
    archived = await client.get("/api/v1/privacy/record-owner/export", headers=owner)
    assert source_id not in archived.text
    assert inputs["goal"] not in archived.text
    assert '"title":"学习"' not in archived.text
    assert archived.json()["personal_weeks"][0]["current"]["logs"][0]["actual_minutes"] == 90


async def test_week_rejects_invalid_mutations_and_keeps_unknown_actuals(client, private_desktop):
    owner = await register(client, "record-owner")
    other = await register(client, "other")
    path = "/api/v1/personal/weeks/2026-11-23"
    assert (await client.get(path)).status_code == 401
    assert (await client.get(path, params={"revision": 1}, headers=owner)).status_code == 404
    assert (await client.get("/api/v1/personal/weeks/2026-11-24", headers=owner)).status_code == 422
    assert (
        await client.put(path + "/plan", headers=owner, json={"revision": 0, "actions": []})
    ).status_code == 409
    capacity = {
        "revision": 0,
        "time_zone": "Asia/Shanghai",
        "capacity_minutes": 30,
        "goal": "试用",
    }
    assert (
        await client.put(
            path + "/capacity",
            headers=owner,
            json={
                **capacity,
                "time_zone": "not-a-zone",
            },
        )
    ).status_code == 422
    source = await client.post(
        RECORDS,
        headers={**other, "Idempotency-Key": str(uuid4())},
        json={"body": "他人资料"},
    )
    assert (
        await client.put(
            path + "/capacity",
            headers=owner,
            json={
                **capacity,
                "source_record_id": source.json()["id"],
            },
        )
    ).status_code == 404
    started = await client.put(path + "/capacity", headers=owner, json=capacity)
    assert started.status_code == 200
    assert (
        await client.put(
            path + "/capacity",
            headers=owner,
            json={
                **capacity,
                "revision": 1,
                "time_zone": "UTC",
            },
        )
    ).status_code == 409
    assert (
        await client.put(
            path + "/plan",
            headers=owner,
            json={
                "revision": 1,
                "actions": [{"title": "超额", "planned_minutes": 31}],
            },
        )
    ).status_code == 409
    assert (
        await client.put(
            path + "/plan",
            headers=owner,
            json={
                "revision": 1,
                "actions": [{"id": str(uuid4()), "title": "不存在", "planned_minutes": 0}],
            },
        )
    ).status_code == 409
    planned = await client.put(
        path + "/plan",
        headers=owner,
        json={
            "revision": 1,
            "actions": [{"title": "保留原始安排", "planned_minutes": 30}],
        },
    )
    action_id = planned.json()["actions"][0]["id"]
    assert (await client.get(path, headers=owner, params={"revision": 99})).status_code == 404
    assert (
        await client.post(
            path + "/adjustment",
            headers=owner,
            json={
                "revision": 2,
                "goal": "暂无实际记录",
            },
        )
    ).status_code == 409
    log = {
        "revision": 2,
        "action_id": action_id,
        "request_key": str(uuid4()),
        "occurred_on": "2026-11-28",
        "completed": True,
    }
    assert (
        await client.post(
            path + "/actual",
            headers=owner,
            json={
                **log,
                "occurred_on": "2026-11-30",
            },
        )
    ).status_code == 422
    assert (
        await client.post(
            path + "/actual",
            headers=owner,
            json={
                **log,
                "action_id": str(uuid4()),
            },
        )
    ).status_code == 404
    completed = await client.post(path + "/actual", headers=owner, json=log)
    assert completed.status_code == 200
    assert completed.json()["logs"][0]["actual_minutes"] is None
    assert completed.json()["actions"][0]["unknown_entries"] == 1
    assert completed.json()["reserved_minutes"] == 0
    assert (
        await client.post(
            path + "/actual",
            headers=owner,
            json={
                **log,
                "actual_minutes": 5,
            },
        )
    ).status_code == 409
    result = await client.put(
        path + "/plan",
        headers=owner,
        json={
            "revision": 3,
            "actions": [
                {"id": action_id, "title": "试图改写完成行动", "planned_minutes": 30},
            ],
        },
    )
    assert result.status_code == 409
    removed = await client.delete("/api/v1/privacy/record-owner", headers=owner)
    assert removed.json()["deleted_counts"]["personal_weeks"] == 1
    assert (await client.get(path, headers=owner)).status_code == 401
    assert (await client.get(RECORDS, headers=other)).json()[0]["body"] == "他人资料"

async def test_week_log_correction_and_withdrawal_keep_history(client, private_desktop):
    owner = await register(client, "record-owner")
    other = await register(client, "other")
    prefix = "/api/v1/personal"
    week = "2026-11-23"
    path = f"{prefix}/weeks/{week}"
    response = await client.put(f"{path}/capacity", headers=owner, json={
        "revision": 0, "time_zone": "Asia/Shanghai", "goal": "完成一份记录",
        "capacity_minutes": 180, "day_minutes": {week: 60},
    })
    assert response.status_code == 200, response.text
    response = await client.put(f"{path}/plan", headers=owner, json={
        "revision": response.json()["revision"],
        "actions": [{"title": "练习", "planned_minutes": 60}],
    })
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["day_minutes"] == {week: 60}
    fields = {
        "action_id": plan["actions"][0]["id"], "occurred_on": week,
        "actual_minutes": 20, "outcome": "实际完成了第一步", "completed": True,
        "revision": plan["revision"], "request_key": str(uuid4()),
    }
    response = await client.post(f"{path}/actual", headers=owner, json=fields)
    assert response.status_code == 200, response.text
    original = response.json()
    entry = original["logs"][0]["revision"]
    amend = f"{path}/actual/{entry}"
    correction = {
        **fields, "revision": original["revision"], "request_key": str(uuid4()),
        "actual_minutes": None, "outcome": "实际只完成准备", "completed": False,
    }
    response = await client.put(amend, headers=owner, json=correction)
    assert response.status_code == 200, response.text
    changed = response.json()
    assert len(changed["logs"]) == 1
    assert changed["actions"][0]["unknown_entries"] == 1
    assert changed["spent_minutes"] == 0 and not changed["actions"][0]["completed"]
    assert (await client.put(amend, headers=owner, json=correction)).json() == changed
    assert (await client.put(amend, headers=owner, json={
        **correction, "revision": changed["revision"], "request_key": str(uuid4()),
    })).status_code == 409
    history = await client.get(path, headers=owner, params={"revision": original["revision"]})
    assert history.json()["logs"] == original["logs"]
    timeline = await client.get(
        f"{prefix}/timeline", headers=owner, params={"kind": "week_progress"},
    )
    assert timeline.status_code == 200, timeline.text
    assert fields["outcome"] not in timeline.text and correction["outcome"] in timeline.text
    ledger = await client.get(f"{prefix}/plans/ledger/{week}", headers=owner)
    assert ledger.json()["spent_minutes"] == 0 and ledger.json()["reserved_minutes"] == 60
    review = await client.post(f"{prefix}/reviews", headers=owner, json={
        "request_key": str(uuid4()), "period_type": "week", "period_start": week,
        "findings": "仅完成准备",
    })
    assert review.status_code == 201, review.text
    assert review.json()["summary"]["unknown_actual_entries"] == 1
    assert review.json()["summary"]["reported_outcome_count"] == 1

    withdrawal = f'{path}/actual/{changed["logs"][0]["revision"]}/withdraw'
    payload = {"revision": changed["revision"], "request_key": str(uuid4())}
    assert (await client.post(withdrawal, headers=other, json=payload)).status_code == 404
    response = await client.post(withdrawal, headers=owner, json=payload)
    assert response.status_code == 200, response.text
    removed = response.json()
    assert removed["logs"] == [] and removed["actions"][0]["unknown_entries"] == 0
    assert (await client.post(withdrawal, headers=owner, json=payload)).json() == removed
    timeline = await client.get(
        f"{prefix}/timeline", headers=owner, params={"kind": "week_progress"},
    )
    assert correction["outcome"] not in timeline.text and fields["outcome"] not in timeline.text
    freshness = await client.get(f'{prefix}/reviews/{review.json()["id"]}/freshness', headers=owner)
    assert freshness.json()["stale"]
