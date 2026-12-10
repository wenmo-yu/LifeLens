"""J1–J6 端到端旅程骨架（M0）。

J1 的「真实资料→可核对消息」片段已落地；后续片段随 M1–M4 填实，
未实现的旅程用 skip 明确登记，绝不以空断言冒充通过。
"""
from __future__ import annotations

import json
from datetime import UTC

import pytest

from app.schemas.personal_import import ImportDraft
from app.services import personal_import as imp

pytestmark = pytest.mark.asyncio


def _draft() -> ImportDraft:
    rows = [
        {"type": "user", "sessionId": "s1", "timestamp": "2026-09-08T09:00:00Z",
         "message": {"role": "user", "content": "我更喜欢上午学习。"}},
        {"type": "assistant", "sessionId": "s1", "timestamp": "2026-09-08T09:01:00Z",
         "message": {"role": "assistant", "content": "记下了。"}},
        {"type": "user", "sessionId": "s1", "timestamp": "2026-10-12T20:00:00Z",
         "message": {"role": "user", "content": "工作日早晨忙，晚上才能集中。"}},
    ]
    return ImportDraft(
        filename="chat.jsonl",
        content="\n".join(json.dumps(r, ensure_ascii=False) for r in rows),
    )


async def test_j1_real_material_to_reviewable_messages():
    """J1 片段：用户提供 AI 对话 → 解析出带时间/角色的可核对消息。"""
    preview = imp.preview(_draft())
    assert preview.format == "claude"
    assert preview.message_count == 3
    assert preview.conversation_count == 1
    # 只保留本人与助手对话，角色可区分，时间可追溯
    roles = {message.role for message in preview.messages}
    assert roles == {"user", "assistant"}
    assert any("上午学习" in message.excerpt for message in preview.messages)
    assert any(message.occurred_at is not None for message in preview.messages)


async def test_j1_to_confirmed_claim(session_factory):
    """J1 完整旅程：真实记录→L0 精确选句→Finding→统一确认事务→Claim。

    不预造 Finding/Claim，全部经统一生产服务写入。API/浏览器等价链路另见
    test_intelligence_api.py，模型生产链路见 test_intelligence_pipeline.py。
    """
    from datetime import date, datetime
    from uuid import uuid4

    from app.models.personal_record import PersonalRecord, PersonalRecordVersion
    from app.services.intelligence import adoption, findings
    from app.services.intelligence import source_refs as refs

    owner = "j1-unified-kernel"
    text = "我喜欢上午集中学习。"
    async with session_factory() as db:
        record_id = str(uuid4())
        db.add(PersonalRecord(
            id=record_id, user_id=owner, request_key=str(uuid4()),
            recorded_at=datetime.now(UTC), revision=1,
        ))
        db.add(PersonalRecordVersion(
            record_id=record_id, revision=1, body=text,
            event_date=date(2026, 9, 8), source_note="self_note",
        ))
        await db.flush()
        ref = {
            "kind": "record", "source_id": record_id, "source_version": "1",
            "span_start": 0, "span_end": len(text),
            "span_hash": refs.span_hash(text, 0, len(text)),
            "subject": "self", "role": "support",
        }
        created = await findings.create(
            db, owner, refs=[ref], statement="用户偏好上午学习",
            category="preference", modality="assertion",
        )
        assert created["status"] == "needs_review"
        result = await adoption.confirm_finding(
            db, owner, request_key="j1-confirm",
            finding_id=created["finding_id"],
            expected_finding_revision=created["revision"],
            decision="confirm", approved_statement="我更适合上午集中学习。",
            purposes=["self"],
        )
        assert result["status"] == "confirmed" and result["claim_id"]

        from app.services import personal_profile as profile
        claims = await profile.list_claims(db, owner)
        assert any(item.id == result["claim_id"] for item in claims)


async def test_j2_cross_source_cognition_and_change(session_factory):
    """J2：多时段、多来源自述在主题时间线中呈现变化、支持、范围与未知项。"""
    from datetime import date, datetime, timedelta
    from uuid import uuid4

    from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
    from app.services import intelligence_topics as topics

    now = datetime.now(UTC)
    async with session_factory() as db:
        owner = "j2-journey"
        old_claim = PersonalClaim(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
            subject_key="learning_time", kind="preference", privacy_scope="personal",
            allowed_purposes=["self"], revision=1, created_at=now,
        )
        new_claim = PersonalClaim(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
            subject_key="learning_time", kind="preference", privacy_scope="personal",
            allowed_purposes=["self"], revision=1, created_at=now,
        )
        db.add(old_claim)
        db.add(new_claim)
        db.add(PersonalClaimVersion(
            claim_id=old_claim.id, revision=1, user_id=owner,
            subject_key="learning_time", value={"text": "我更喜欢上午学习。"},
            valid_from=date(2026, 9, 8), valid_to=None, date_precision="day",
            known_from=now - timedelta(days=60), known_to=None,
            recorded_at=now, approval_status="confirmed",
            source_refs=["chat-insight:sep-chat"], supersedes_id=None,
            context_excerpt="我更喜欢上午学习。",
        ))
        db.add(PersonalClaimVersion(
            claim_id=new_claim.id, revision=1, user_id=owner,
            subject_key="learning_time", value={"text": "工作日早晨忙，晚上学习更合适。"},
            valid_from=date(2026, 10, 12), valid_to=None, date_precision="day",
            known_from=now - timedelta(days=10), known_to=None,
            recorded_at=now, approval_status="confirmed",
            source_refs=["record:oct-note"], supersedes_id=old_claim.id,
            context_excerpt="工作日早晨忙，晚上学习更合适。",
        ))
        await db.flush()

        page = await topics.topic_timeline(db, owner, limit=20)
        topic = next(item for item in page["topics"] if item["topic_key"] == "learning_time")
        entries = topic["entries"]
        assert len(entries) == 2
        assert [item["statement"] for item in entries] == [
            "我更喜欢上午学习。", "工作日早晨忙，晚上学习更合适。",
        ]
        # 变化被显式呈现：新版本反例指向旧陈述，支持来源保持精确且不混淆
        assert entries[1]["counter"][0]["statement"] == "我更喜欢上午学习。"
        assert entries[0]["support"] == ["chat-insight:sep-chat"]
        assert entries[1]["support"] == ["record:oct-note"]
        # 明确未知项与本地聚合标识，不宣称语义综合或跨场景稳定规律
        assert page["is_semantic_synthesis"] is False
        assert "current_applicability_unknown" in entries[1]["unknowns"]


async def test_j3_evidence_driven_interview(session_factory):
    """J3：未解决认知生成带证据的追问；回答经确认形成新自述，不改写旧结论。"""
    from datetime import datetime
    from uuid import uuid4

    from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
    from app.services import intelligence_interview as interview
    from app.services import personal_profile as profile

    now = datetime.now(UTC)
    async with session_factory() as db:
        owner = "j3-journey"
        claim = PersonalClaim(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
            subject_key="custom.j3_topic", kind="preference", privacy_scope="personal",
            allowed_purposes=["self"], revision=1, created_at=now,
        )
        db.add(claim)
        db.add(PersonalClaimVersion(
            claim_id=claim.id, revision=1, user_id=owner, subject_key=claim.subject_key,
            value={"text": "我大概喜欢阅读。"}, valid_from=None, valid_to=None,
            date_precision="unknown", known_from=now, known_to=None, recorded_at=now,
            approval_status="confirmed", source_refs=[], supersedes_id=None,
            context_excerpt="我大概喜欢阅读。",
        ))
        await db.flush()

        page = await interview.question_candidates(db, owner, limit=20)
        candidate = next(
            item for item in page["candidates"] if item["topic_key"] == "custom.j3_topic"
        )
        assert candidate["trigger"] in {"no_precise_source", "time_unknown"}
        assert candidate["question_version"] == 1
        assert candidate["prompt"]

        # 用户回答形成新的自述候选，确认后是独立的新版本；旧陈述不被就地改写。
        new_claim = await profile.create_claim(
            db, owner,
            {
                "subject_key": "custom.j3_topic", "kind": "self_report",
                "value": {"text": "我通常在周末上午阅读一小时。"},
                "source_refs": ["manual:profile"], "date_precision": "day",
            },
            request_key=str(uuid4()),
        )
        confirmed = await profile.decide_claim(
            db, owner, new_claim.id, new_claim.revision, "confirm"
        )
        assert confirmed.approval_status == "confirmed"
        old = await db.get(PersonalClaimVersion, (claim.id, 1))
        assert old.value["text"] == "我大概喜欢阅读。"


async def test_j4_personalised_assistant(session_factory):
    """J4：助手在选中陈述范围内去重重复表达、单独呈现反例，且用途经 Gate 校验。"""
    from datetime import datetime
    from uuid import uuid4

    from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
    from app.services import intelligence_assistant as assistant

    now = datetime.now(UTC)
    async with session_factory() as db:
        owner = "j4-journey"
        old = PersonalClaim(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
            subject_key="custom.j4_topic", kind="preference", privacy_scope="personal",
            allowed_purposes=["self"], revision=1, created_at=now,
        )
        new = PersonalClaim(
            id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
            subject_key="custom.j4_topic", kind="preference", privacy_scope="personal",
            allowed_purposes=["self"], revision=1, created_at=now,
        )
        db.add(old)
        db.add(new)
        for claim, text, supersedes in (
            (old, "我更喜欢上午学习。", None),
            (new, "晚上学习更合适。", old.id),
        ):
            db.add(PersonalClaimVersion(
                claim_id=claim.id, revision=1, user_id=owner, subject_key=claim.subject_key,
                value={"text": text}, valid_from=None, valid_to=None, date_precision="day",
                known_from=now, known_to=None, recorded_at=now,
                approval_status="confirmed", source_refs=[f"record:{claim.id}:1"],
                supersedes_id=supersedes, context_excerpt=text,
            ))
        await db.flush()

        brief = await assistant.balanced_context(
            db, owner, claim_ids=[old.id, new.id], purpose="self"
        )
        topic = next(item for item in brief["topics"] if item["topic_key"] == "custom.j4_topic")
        supports = [item["statement"] for item in topic["support_statements"]]
        counters = [item["statement"] for item in topic["counter_statements"]]
        assert "晚上学习更合适。" in supports
        assert "我更喜欢上午学习。" in counters
        assert brief["is_semantic_synthesis"] is False
        # 超出授权的用途不得读取（self only 的陈述不能用于 export）
        exported = await assistant.balanced_context(
            db, owner, claim_ids=[old.id, new.id], purpose="export"
        )
        assert all(not item["topics"] for item in [exported])


@pytest.fixture
def private_workspace(monkeypatch):
    """J5/J6 走真实 HTTP 链路，需要启用账号授权的个人工作区。"""
    from app.core.config import get_settings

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


@pytest.fixture
def executor(client):
    """复用 API fixture 的隔离引擎，驱动后台 worker 处理一个任务。"""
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


async def _seed_confirmed_goal_cognition(client, executor, monkeypatch, owner_name="j5-owner"):
    """真实链路：导入→分析(provider stub)→确认认知为 planning 用途。

    返回 (auth, insight_id, revision, source_id, ROOT, item_route)。
    """
    import json

    import httpx
    from test_chat_archive_s7 import (
        ROOT,
        begin_run,
        import_archive,
        owner,
        scan_archive,
    )

    from app.services import chat_analysis
    from app.services import personal_decision_model as gateway

    auth = await owner(client, owner_name)
    batch = await import_archive(client, auth, await scan_archive(client, auth))
    session = (await client.get(ROOT + "/conversations", headers=auth)).json()[0]
    message_id, _run_id = await begin_run(client, auth, session["id"])

    output = {"candidates": [
        {"kind": "goal", "message_id": message_id, "quote": "我喜欢早晨学习。"},
    ]}

    async def respond(request):
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(output, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 25},
            },
        )

    original = gateway._provider

    def mock(target):
        provider = original(target)
        provider.transport = httpx.MockTransport(respond)
        return provider

    monkeypatch.setattr(gateway, "_provider", mock)
    assert await chat_analysis.process_one(executor)

    insights = (await client.get(ROOT + "/insights", headers=auth)).json()
    assert insights, "分析未产生认知"
    insight = insights[0]
    item_route = f"{ROOT}/insights/{insight['id']}"
    reviewed = await client.post(item_route + "/decision", headers=auth, json={
        "revision": insight["revision"], "status": "confirmed",
        "purposes": ["planning"], "statement": "我想制定早晨学习计划。",
    })
    assert reviewed.status_code == 200, reviewed.text
    return auth, insight["id"], reviewed.json()["revision"], batch["id"], ROOT, item_route


async def test_j5_cognition_to_action(client, executor, monkeypatch, private_workspace):
    """J5：确认的认知无需手工搬运即可投影为目标草稿。"""
    auth, insight_id, revision, _source_id, ROOT, item_route = (
        await _seed_confirmed_goal_cognition(client, executor, monkeypatch, "j5-journey")
    )
    projected = await client.post(item_route + "/projection", headers=auth, json={
        "revision": revision, "kind": "goal", "title": "完成早间学习计划",
    })
    assert projected.status_code == 200, projected.text
    goal_id = projected.json()["id"]
    goals = (await client.get(ROOT + "/goals", headers=auth)).json()
    assert any(goal["id"] == goal_id and goal["status"] == "draft" for goal in goals)
    # 认知记录已挂上派生目标谱系，不需要用户手工复制内容
    refreshed = next(
        item for item in (await client.get(ROOT + "/insights", headers=auth)).json()
        if item["id"] == insight_id
    )
    assert any(
        target["kind"] == "goal" and target["id"] == goal_id
        for target in refreshed["targets"]
    )


async def test_j6_continuous_update_and_correction(
    client, executor, monkeypatch, private_workspace
):
    """J6：删除来源后派生目标被撤回，实现认知→行动的持续纠错闭环。"""
    auth, _insight_id, revision, source_id, ROOT, item_route = (
        await _seed_confirmed_goal_cognition(client, executor, monkeypatch, "j6-journey")
    )
    projected = await client.post(item_route + "/projection", headers=auth, json={
        "revision": revision, "kind": "goal", "title": "持续纠错的目标",
    })
    assert projected.status_code == 200, projected.text
    assert (await client.get(ROOT + "/goals", headers=auth)).json(), "投影后应有目标草稿"

    # 撤回来源：派生目标随之撤回，避免失去原文依据的目标继续保留
    removed = await client.delete(f"{ROOT}/conversations/imports/{source_id}", headers=auth)
    assert removed.status_code == 200, removed.text
    assert (await client.get(ROOT + "/goals", headers=auth)).json() == []
    insight = next(
        (item for item in (await client.get(ROOT + "/insights", headers=auth)).json()),
        None,
    )
    assert insight is None or insight.get("status") != "confirmed"
