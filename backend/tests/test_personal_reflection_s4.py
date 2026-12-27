import json
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.core.config import get_settings
from app.services.personal_calendar import DEFAULT_ZONE

WEEK = date(2026, 12, 7)
REVIEWS = "/api/v1/personal/reviews"
ARTIFACTS = "/api/v1/personal/artifacts"
MIGRATIONS = "/api/v1/personal/migrations"
CLAIMS = "/api/v1/personal/profile/claims"
FIXTURE = Path(__file__).parent / "fixtures" / "careerlens_export_synthetic.json"


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "reflection-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-s4-reflection-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def register(client, user_id):
    result = await client.post(
        "/api/v1/auth/register",
        json={"user_id": user_id, "name": "S4 test owner"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


def key():
    return str(uuid.uuid4())


async def seed_week(client, headers):
    week = await client.put(
        f"/api/v1/personal/weeks/{WEEK}/capacity", headers=headers,
        json={"revision": 0, "time_zone": "Asia/Shanghai",
              "capacity_minutes": 480, "goal": "完成一次复盘"},
    )
    assert week.status_code == 200, week.text
    goal = await client.post("/api/v1/personal/goals", headers=headers, json={
        "request_key": key(), "title": "完成复盘闭环", "domain": "personal",
        "priority": 1, "success_criteria": "导出产物", "status": "active",
    })
    assert goal.status_code == 201, goal.text
    goal = goal.json()
    plan = await client.post("/api/v1/personal/plans", headers=headers, json={
        "request_key": key(), "week_start": WEEK.isoformat(), "goal_ids": [goal["id"]],
        "actions": [{
            "title": "整理本周资料", "goal_ids": [goal["id"]], "planned_minutes": 120,
            "depends_on": [], "origin": "manual",
        }],
        "revisions": {"capacity_revision": week.json()["revision"], "ledger_revision": 0,
                      "goal_revisions": {goal["id"]: goal["revision"]}},
    })
    assert plan.status_code == 201, plan.text
    plan = plan.json()
    activated = await client.post(f"/api/v1/personal/plans/{plan['id']}/activate",
        headers=headers, json={
            "plan_id": plan["id"], "revision": plan["revision"],
            "revisions": {"capacity_revision": week.json()["revision"], "ledger_revision": 0,
                          "goal_revisions": {goal["id"]: goal["revision"]}},
        })
    assert activated.status_code == 200, activated.text
    progress = await client.post(f"/api/v1/personal/plans/{plan['id']}/progress",
        headers=headers, json={
            "plan_id": plan["id"], "revision": plan["revision"], "request_key": key(),
            "action_id": plan["actions"][0]["id"], "occurred_on": WEEK.isoformat(),
            "actual_minutes": 90, "outcome": "已完成初稿", "completed": True,
            "revisions": {"capacity_revision": week.json()["revision"], "ledger_revision": 1,
                          "goal_revisions": {}},
        })
    assert progress.status_code == 200, progress.text
    return goal


async def test_review_versions_and_artifacts(client, private_desktop):
    owner = await register(client, "reflection-owner")
    other = await register(client, "another-owner")
    await seed_week(client, owner)

    created = await client.post(REVIEWS, headers=owner, json={
        "request_key": key(), "period_type": "week", "period_start": WEEK.isoformat(),
        "findings": "计划与实际基本一致",
        "next_adjustment": "下周保留实践时间", "status": "confirmed",
    })
    assert created.status_code == 201, created.text
    review = created.json()
    assert review["period_end"] == (WEEK + timedelta(days=6)).isoformat()
    assert review["summary"]["plan_count"] == 1
    assert review["summary"]["known_actual_minutes"] == 90
    assert (await client.get(REVIEWS, headers=other)).json() == []

    revised = await client.post(f"{REVIEWS}/{review['id']}/revision", headers=owner, json={
        "request_key": key(), "findings": "补充：超时风险已记录",
        "next_adjustment": "下周缩短阅读", "status": "confirmed",
    })
    assert revised.status_code == 200 and revised.json()["revision"] == 2
    assert "补充" in revised.json()["findings"]

    artifact = await client.post(ARTIFACTS, headers=owner, json={
        "request_key": key(), "artifact_type": "review_report",
        "title": "本周复盘报告", "review_id": review["id"],
    })
    assert artifact.status_code == 201, artifact.text
    saved = artifact.json()
    assert "已知实际投入 90 分钟" in saved["content"]["markdown"]
    assert saved["input_manifest"]["excluded_categories"]

    edited = await client.patch(f"{ARTIFACTS}/{saved['id']}", headers=owner, json={
        "content": {"markdown": "# 本周复盘报告\n\n用户确认版"}, "title": "本周复盘（已确认）",
    })
    assert edited.status_code == 200 and edited.json()["version"] == 2
    downloaded = await client.get(f"{ARTIFACTS}/{saved['id']}/export", headers=owner)
    assert downloaded.status_code == 200 and "用户确认版" in downloaded.text
    as_json = await client.get(f"{ARTIFACTS}/{saved['id']}/export", headers=owner,
                               params={"format": "json"})
    assert as_json.status_code == 200 and as_json.json()["version"] == 2
    assert (await client.get(f"{ARTIFACTS}/{saved['id']}", headers=other)).status_code == 404

    token = await client.post("/api/v1/auth/tokens", headers=owner, json={
        "user_id": "reflection-owner", "name": "只能写入", "scopes": ["write"],
    })
    assert token.status_code == 200, token.text
    writer = {"Authorization": "Bearer " + token.json()["token"]}
    assert (await client.delete(f"{ARTIFACTS}/{saved['id']}", headers=writer)).status_code == 403
    assert (await client.delete(f"{ARTIFACTS}/{saved['id']}", headers=owner)).status_code == 204
    assert (await client.get(f"{ARTIFACTS}/{saved['id']}", headers=owner)).status_code == 404
    archive = await client.get("/api/v1/privacy/reflection-owner/export", headers=owner)
    assert archive.status_code == 200 and "用户确认版" not in archive.text


async def test_context_pack_excludes_sensitive(client, private_desktop):
    owner = await register(client, "reflection-owner")
    claim = await client.post(CLAIMS, headers={**owner, "Idempotency-Key": key()}, json={
        "subject_key": "self_report.current_focus", "kind": "self_report",
        "value": {"text": "目前专注个人规划"}, "privacy_scope": "personal",
        "source_refs": ["manual:profile"],
    })
    assert claim.status_code == 201, claim.text
    claim_id = claim.json()["id"]
    confirmed = await client.post(f"{CLAIMS}/{claim_id}/decision", headers=owner,
        json={"revision": claim.json()["revision"], "decision": "confirm"})
    assert confirmed.status_code == 200
    sensitive = await client.post(CLAIMS, headers={**owner, "Idempotency-Key": key()}, json={
        "subject_key": "reflection.note", "kind": "reflection",
        "value": {"text": "私密日记内容"}, "privacy_scope": "sensitive",
        "source_refs": ["manual:profile"],
    })
    await client.post(f"{CLAIMS}/{sensitive.json()['id']}/decision", headers=owner,
        json={"revision": sensitive.json()["revision"], "decision": "confirm"})

    default_pack = await client.post(ARTIFACTS, headers=owner, json={
        "request_key": key(), "artifact_type": "context_pack", "title": "默认上下文包",
    })
    assert default_pack.status_code == 201, default_pack.text
    assert "目前专注个人规划" not in default_pack.json()["content"]["markdown"]
    refused = await client.post(ARTIFACTS + "/context-preview", headers=owner, json={
        "claim_ids": [sensitive.json()["id"]],
    })
    assert refused.status_code == 409
    selection = {"claim_ids": [claim_id]}
    preview = await client.post(ARTIFACTS + "/context-preview", headers=owner, json=selection)
    assert preview.status_code == 200, preview.text
    pack = await client.post(ARTIFACTS, headers=owner, json={
        "request_key": key(), "artifact_type": "context_pack", "title": "我的上下文包",
        "context_selection": selection, "preview_hash": preview.json()["preview_hash"],
    })
    assert pack.status_code == 201, pack.text
    body = pack.json()["content"]["markdown"]
    assert "目前专注个人规划" in body
    assert "私密日记内容" not in body
    assert pack.json()["input_manifest"]["excluded_categories"]
    rejected = await client.post(ARTIFACTS, headers=owner, json={
        "request_key": key(), "artifact_type": "context_pack", "title": "敏感上下文包",
        "privacy_scope": "sensitive",
    })
    assert rejected.status_code == 409


async def test_review_revision_retry_and_history_are_distinct(client, private_desktop):
    owner = await register(client, "reflection-owner")
    initial = await client.post(REVIEWS, headers=owner, json={
        "request_key": key(), "period_type": "week", "period_start": WEEK.isoformat(),
        "findings": "第一版观察",
    })
    assert initial.status_code == 201, initial.text
    path = f"{REVIEWS}/{initial.json()['id']}/revision"
    revision = {"request_key": key(), "findings": "修订观察", "status": "confirmed"}
    latest = await client.post(path, headers=owner, json=revision)
    assert latest.status_code == 200, latest.text
    replay = await client.post(path, headers=owner, json=revision)
    assert replay.json()["id"] == latest.json()["id"]
    changed = await client.post(path, headers=owner, json={**revision, "status": "draft"})
    assert changed.status_code == 409
    stale = await client.post(path, headers=owner, json={**revision, "request_key": key()})
    assert stale.status_code == 409


async def test_empty_review_reports_insufficient_data(client, private_desktop):
    owner = await register(client, "reflection-owner")
    created = await client.post(REVIEWS, headers=owner, json={
        "request_key": key(), "period_type": "week", "period_start": WEEK.isoformat(),
    })
    assert created.status_code == 201, created.text
    assert created.json()["summary"]["insufficient_data"] is True
    artifact = await client.post(ARTIFACTS, headers=owner, json={
        "request_key": key(), "artifact_type": "review_report", "title": "空周期",
        "review_id": created.json()["id"],
    })
    assert artifact.status_code == 201, artifact.text
    assert "资料不足" in artifact.json()["content"]["markdown"]


async def test_withdrawn_claim_revokes_reviews_and_all_artifact_versions(client, private_desktop):
    # Use the CURRENT week: a historical period intentionally omits claims
    # created now from its frozen snapshot, so withdrawal cannot cascade.
    today = datetime.now(ZoneInfo(DEFAULT_ZONE)).date()
    current_week = today - timedelta(days=today.weekday())
    owner = await register(client, "reflection-owner")
    claims = []
    for text in ("请撤回的合成陈述", "仍可使用的合成陈述"):
        response = await client.post(CLAIMS, headers={**owner, "Idempotency-Key": key()}, json={
            "subject_key": "reflection.note", "kind": "reflection",
            "value": {"text": text}, "privacy_scope": "personal",
        })
        assert response.status_code == 201, response.text
        claim = response.json()
        confirmed = await client.post(f"{CLAIMS}/{claim['id']}/decision", headers=owner,
            json={"revision": claim["revision"], "decision": "confirm"})
        assert confirmed.status_code == 200, confirmed.text
        claims.append(confirmed.json())

    review = await client.post(REVIEWS, headers=owner, json={
        "request_key": key(), "period_type": "week", "period_start": current_week.isoformat(),
    })
    assert review.status_code == 201, review.text
    selection = {"claim_ids": [claim["id"] for claim in claims]}
    preview = await client.post(ARTIFACTS + "/context-preview", headers=owner, json=selection)
    assert preview.status_code == 200, preview.text
    pack = await client.post(ARTIFACTS, headers=owner, json={
        "request_key": key(), "artifact_type": "context_pack", "title": "多来源产物",
        "context_selection": selection, "preview_hash": preview.json()["preview_hash"],
    })
    assert pack.status_code == 201, pack.text
    artifact_url = f"{ARTIFACTS}/{pack.json()['id']}"
    assert len(pack.json()["source_refs"]) == 2
    edited = await client.patch(artifact_url, headers=owner, json={
        "content": {"markdown": "请撤回的合成陈述 · 独立修订"},
    })
    assert edited.status_code == 200

    claim = claims[0]
    removed = await client.delete(f"{CLAIMS}/{claim['id']}", headers=owner,
                                  params={"revision": claim["revision"]})
    assert removed.status_code == 204, removed.text
    assert (await client.get(REVIEWS, headers=owner)).json() == []
    assert (await client.get(ARTIFACTS, headers=owner)).json() == []
    assert (await client.get(artifact_url, headers=owner, params={"version": 1})).status_code == 404
    assert (await client.get(artifact_url + "/export", headers=owner)).status_code == 404
    archive = await client.get("/api/v1/privacy/reflection-owner/export", headers=owner)
    assert archive.status_code == 200 and "请撤回的合成陈述" not in archive.text
    assert (await client.get(f"{CLAIMS}/{claims[1]['id']}", headers=owner)).status_code == 200
    replacement = await client.post(REVIEWS, headers=owner, json={
        "request_key": key(), "period_type": "week", "period_start": current_week.isoformat(),
    })
    assert replacement.status_code == 201, replacement.text
    assert replacement.json()["revision"] == 2
    saved_claims = replacement.json()["input_snapshot"]["claims"]
    assert [item["id"] for item in saved_claims] == [claims[1]["id"]]


async def test_migration_preview_commit_and_idempotency(client, private_desktop):
    owner = await register(client, "reflection-owner")
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    request_key = key()
    preview = await client.post(f"{MIGRATIONS}/preview", headers=owner, json={
        "request_key": request_key, "schema_version": payload["schema_version"],
        "payload": payload,
    })
    assert preview.status_code == 201, preview.text
    batch = preview.json()
    assert batch["summary"]["supported"] == {
        "profile": 1, "evidence": 1, "learning_progress": 1,
    }
    assert "job_analyses" in batch["summary"]["unsupported_types"]
    assert batch["status"] == "preview"

    repeat = await client.post(f"{MIGRATIONS}/preview", headers=owner, json={
        "request_key": request_key, "schema_version": payload["schema_version"],
        "payload": payload,
    })
    assert repeat.status_code == 201 and repeat.json()["id"] == batch["id"]

    committed = await client.post(f"{MIGRATIONS}/{batch['id']}/commit", headers=owner)
    assert committed.status_code == 200, committed.text
    assert committed.json()["summary"]["committed_count"] == 3
    records = (await client.get("/api/v1/personal/records", headers=owner)).json()
    assert len(records) == 3
    assert all("迁移自 CareerLens" in item["body"] for item in records)
    assert any("虚构数据看板" in item["body"] for item in records)
    assert any(payload["evidence"][0]["content"] in item["body"] for item in records)
    assert any("历史工时 6 小时" in item["body"] for item in records)
    again = await client.post(f"{MIGRATIONS}/{batch['id']}/commit", headers=owner)
    assert again.status_code == 200 and again.json()["summary"]["committed_count"] == 3
    mapping = again.json()["mapping"]
    assert mapping == committed.json()["mapping"]
    assert all("target_id" in item for entries in mapping.values() for item in entries)
    assert len((await client.get("/api/v1/personal/records", headers=owner)).json()) == 3

    replay = await client.post(f"{MIGRATIONS}/preview", headers=owner, json={
        "request_key": request_key, "schema_version": payload["schema_version"], "payload": payload,
    })
    assert replay.status_code == 201 and replay.json() == again.json()

    bad = await client.post(f"{MIGRATIONS}/preview", headers=owner, json={
        "request_key": key(), "schema_version": "9.9", "payload": payload,
    })
    assert bad.status_code == 409


async def test_year_review_includes_all_week_windows(client, private_desktop):
    owner = await register(client, "reflection-owner")
    late_week = date(2026, 4, 6)
    week = await client.put(
        f"/api/v1/personal/weeks/{late_week}/capacity", headers=owner,
        json={"revision": 0, "time_zone": "Asia/Shanghai",
              "capacity_minutes": 480, "goal": "年度复盘覆盖后段周窗口"},
    )
    assert week.status_code == 200, week.text
    goal = await client.post("/api/v1/personal/goals", headers=owner, json={
        "request_key": key(), "title": "年度后段目标", "domain": "personal",
        "priority": 1, "success_criteria": "被年复盘统计", "status": "active",
    })
    assert goal.status_code == 201
    goal = goal.json()
    plan = await client.post("/api/v1/personal/plans", headers=owner, json={
        "request_key": key(), "week_start": late_week.isoformat(),
        "goal_ids": [goal["id"]],
        "actions": [{"title": "后段实践", "goal_ids": [goal["id"]],
                     "planned_minutes": 120, "depends_on": [], "origin": "manual"}],
        "revisions": {"capacity_revision": week.json()["revision"], "ledger_revision": 0,
                      "goal_revisions": {goal["id"]: goal["revision"]}},
    })
    assert plan.status_code == 201, plan.text

    review = await client.post(REVIEWS, headers=owner, json={
        "request_key": key(), "period_type": "year", "period_start": "2026-01-01",
        "findings": "年度窗口覆盖完整", "next_adjustment": "继续", "status": "confirmed",
    })
    assert review.status_code == 201, review.text
    summary = review.json()["summary"]
    assert summary["plan_count"] == 1
    assert summary["week_capacity_minutes"] >= 480


async def test_review_schedule_trigger_is_idempotent(session_factory):
    from datetime import UTC, datetime

    from sqlalchemy import func, select

    from app.models.personal_reflection import PersonalReview, PersonalReviewSchedule
    from app.services import personal_reflection as reflection

    schedule_id = str(uuid.uuid4())
    async with session_factory() as db:
        db.add(PersonalReviewSchedule(
            id=schedule_id, user_id="scheduler-owner", period_type="week",
            period_start=WEEK, status="active",
            created_at=datetime.now(UTC), updated_at=datetime.now(UTC),
        ))
        await db.commit()

    async with session_factory() as db:
        triggered = await reflection.trigger_due_reviews(
            db, today=WEEK + timedelta(days=7)
        )
        await db.commit()
    assert len(triggered) == 1
    assert triggered[0].period_start == WEEK + timedelta(days=7)

    async with session_factory() as db:
        review = await db.scalar(select(PersonalReview).where(
            PersonalReview.user_id == "scheduler-owner"
        ))
        assert review is not None
        assert review.status == "draft" and "自动生成" in review.findings
        schedule = await db.get(PersonalReviewSchedule, schedule_id)
        schedule.period_start = WEEK
        await db.commit()

    async with session_factory() as db:
        before = await db.scalar(select(func.count(PersonalReview.id)))
        assert before == 1
        await reflection.trigger_due_reviews(db, today=WEEK + timedelta(days=7))
        await db.commit()

    async with session_factory() as db:
        count = await db.scalar(select(func.count(PersonalReview.id)))
        assert count == 1
