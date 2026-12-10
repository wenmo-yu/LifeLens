"""S7 archive scope, provenance, processing and review regressions."""

import json
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest

from app.core.config import get_settings
from app.services import chat_analysis
from app.services import personal_decision_model as gateway

ROOT = "/api/v1/personal"
CSV = (
    "conversation_id,title,kind,message_id,sender_id,sender_name,occurred_at,message_type,text\n"
    "direct-1,访谈,direct,m1,self,同昵称,2026-06-20T00:05:00+08:00,text,我喜欢早晨学习。\n"
    "direct-1,访谈,direct,m2,friend,同昵称,2026-06-20T10:05:00+08:00,text,我喜欢夜间学习。\n"
    "direct-1,访谈,direct,m3,self,同昵称,2026-06-20T10:10:00+08:00,reply,他人原话\n"
    "direct-2,其他,direct,m9,friend,同昵称,2026-06-20T10:10:00+08:00,text,不应导入\n"
)

pytestmark = pytest.mark.asyncio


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


async def owner(client, user_id="s7-owner"):
    result = await client.post(
        "/api/v1/auth/register",
        headers={
            "X-Registration-Secret": "fixture-only",
        },
        json={"user_id": user_id, "name": "Synthetic archive"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


async def scan_archive(client, auth, csv=CSV, *, selection="访谈", date="2026-06-20"):
    scanned = await client.post(
        ROOT + "/conversations/scan",
        headers=auth,
        files={
            "files": ("synthetic.csv", csv.encode(), "text/csv"),
        },
        data={"account": "test", "time_zone": "Asia/Shanghai"},
    )
    assert scanned.status_code == 200, scanned.text
    scan = scanned.json()["id"]
    rows = await client.get(f"{ROOT}/conversations/scans/{scan}/sessions", headers=auth)
    assert rows.status_code == 200, rows.text
    link = next(row["key"] for row in rows.json()["items"] if row["title"] == selection)
    return {
        "scan_id": scan,
        "sessions": [link],
        "selves": {link: "self"},
        "since": date,
        "until": date,
    }


async def import_archive(client, auth, selection):
    preview = await client.post(ROOT + "/conversations/preview", headers=auth, json=selection)
    assert preview.status_code == 200, preview.text
    request = {
        "selection": selection,
        "fingerprint": preview.json()["fingerprint"],
        "request_key": str(uuid4()),
    }
    batch = await client.post(ROOT + "/conversations/imports", headers=auth, json=request)
    assert batch.status_code == 201, batch.text
    again = await client.post(ROOT + "/conversations/imports", headers=auth, json=request)
    assert again.json() == batch.json()
    return batch.json()


async def test_overlap_and_hard_delete_respect_origin_and_scope(client):
    auth = await owner(client)
    outsider = await owner(client, "s7-other")
    first = await scan_archive(client, auth)
    assert (
        await client.post(ROOT + "/conversations/preview", headers=outsider, json=first)
    ).status_code == 404
    a = await import_archive(client, auth, first)
    assert a["summary"]["new"] == 3
    b = await import_archive(client, auth, await scan_archive(client, auth))
    assert b["summary"]["duplicate"] == 3 and b["summary"]["new"] == 0
    conversations = await client.get(ROOT + "/conversations", headers=auth)
    assert [row["title"] for row in conversations.json()] == ["访谈"]
    session_id = conversations.json()[0]["id"]
    route = f"{ROOT}/conversations/{session_id}/messages"
    result = await client.get(route, headers=auth)
    assert len(result.json()["items"]) == 3
    self_message = next(row for row in result.json()["items"] if "早晨" in row["text"])
    assert self_message["self"]
    assert (await client.get(route, headers=outsider)).status_code == 404
    source = f"{ROOT}/conversations/imports/{a['id']}"
    revoked = await client.delete(source, headers=auth)
    assert revoked.json() == {"lost": 0, "retained": 3}
    message = f"{route}/{self_message['id']}"
    assert len((await client.get(message, headers=auth)).json()["sources"]) == 1
    assert (await client.delete(message, headers=auth)).status_code == 204
    assert (await client.get(message, headers=auth)).status_code == 404
    reimported = await import_archive(client, auth, await scan_archive(client, auth))
    assert reimported["summary"]["blocked"] == 1
    assert len((await client.get(route, headers=auth)).json()["items"]) == 2


async def test_paste_unknown_speakers_without_model_can_archive(client):
    auth = await owner(client)
    scan = await client.post(
        ROOT + "/conversations/scan",
        headers=auth,
        data={
            "account": "test",
            "time_zone": "Asia/Shanghai",
            "title": "摘录",
            "pasted": "复制下来的一段聊天，日期和说话者未知。",
        },
    )
    assert scan.status_code == 200, scan.text
    identifier = scan.json()["id"]
    body = (
        await client.get(f"{ROOT}/conversations/scans/{identifier}/sessions", headers=auth)
    ).json()
    key = body["items"][0]["key"]
    result = await import_archive(
        client,
        auth,
        {
            "scan_id": identifier,
            "sessions": [key],
            "include_undated": True,
        },
    )
    assert result["summary"]["unknown_sender"] == result["summary"]["undated"] == 1
    session = (await client.get(ROOT + "/conversations", headers=auth)).json()[0]
    preview = await client.post(
        ROOT + "/analysis/preview",
        headers=auth,
        json={
            "session_id": session["id"],
            "time_zone": "Asia/Shanghai",
            "budget": 10_000,
            "include_undated": True,
        },
    )
    assert preview.status_code == 409


@pytest.fixture
def executor(client):
    # The API fixture owns an isolated engine and exposes its normal session dependency.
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


async def begin_run(client, auth, session_id):
    selected = {"session_id": session_id, "time_zone": "Asia/Shanghai", "budget": 12_000}
    preview = await client.post(ROOT + "/analysis/preview", headers=auth, json=selected)
    assert preview.status_code == 200, preview.text
    assert preview.json()["selected"] == 1
    assert "他人原话" not in preview.text and "夜间学习" not in preview.text
    start = await client.post(
        ROOT + "/analysis/runs",
        headers=auth,
        json={
            "selection": selected,
            "confirmed": True,
            "request_key": str(uuid4()),
            "fingerprint": preview.json()["fingerprint"],
        },
    )
    assert start.status_code == 201, start.text
    return preview.json()["samples"][0]["message_id"], start.json()["id"]


async def test_analysis_quote_review_and_withdrawal(client, executor, monkeypatch):
    auth = await owner(client)
    batch = await import_archive(client, auth, await scan_archive(client, auth))
    session = (await client.get(ROOT + "/conversations", headers=auth)).json()[0]
    message_id, run_id = await begin_run(client, auth, session["id"])
    output = {
        "candidates": [
            {
                "kind": "preference",
                "message_id": message_id,
                "quote": "我喜欢早晨学习。",
            }
        ]
    }

    async def respond(request):
        assert "夜间学习" not in request.content.decode()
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
    task = (await client.get(f"{ROOT}/analysis/runs/{run_id}", headers=auth)).json()
    assert task["status"] == "waiting_review" and task["prompt_tokens"] == 80
    assert (await client.get(ROOT + "/profile/claims", headers=auth)).json() == []
    insight = (await client.get(ROOT + "/insights", headers=auth)).json()[0]
    action = f"{ROOT}/insights/{insight['id']}"
    citations = (await client.get(action + "/evidence", headers=auth)).json()
    assert citations[0]["message_id"] == message_id and citations[0]["quote"] == "我喜欢早晨学习。"
    saved = await client.post(
        action + "/decision",
        headers=auth,
        json={
            "status": "confirmed",
            "revision": 1,
            "purposes": ["self"],
        },
    )
    assert saved.status_code == 200, saved.text
    claims = (await client.get(ROOT + "/profile/claims", headers=auth)).json()
    assert claims[0]["allowed_purposes"] == ["self"]
    gone = await client.delete(f"{ROOT}/conversations/imports/{batch['id']}", headers=auth)
    assert gone.status_code == 200, gone.text
    assert (await client.get(action + "/evidence", headers=auth)).json() == []
    assert (await client.get(ROOT + "/profile/claims", headers=auth)).json() == []


async def test_dispatched_result_is_discarded_when_source_removed(client, executor, monkeypatch):
    auth = await owner(client)
    batch = await import_archive(client, auth, await scan_archive(client, auth))
    session = (await client.get(ROOT + "/conversations", headers=auth)).json()[0]
    message_id, task_id = await begin_run(client, auth, session["id"])

    class RevokedProvider:
        async def generate_json_with_usage(self, *, before_dispatch, **kwargs):
            await before_dispatch()
            revoked = await client.delete(
                f"{ROOT}/conversations/imports/{batch['id']}", headers=auth
            )
            assert revoked.status_code == 200
            return {
                "candidates": [
                    {
                        "kind": "preference",
                        "message_id": message_id,
                        "quote": "我喜欢早晨学习。",
                    }
                ]
            }, {"input_tokens": 80, "output_tokens": 25}

    monkeypatch.setattr(gateway, "_provider", lambda _: RevokedProvider())
    assert not await chat_analysis.process_one(executor)
    task = await client.get(f"{ROOT}/analysis/runs/{task_id}", headers=auth)
    assert task.json()["status"] == "cancelled"
    assert (await client.get(ROOT + "/insights", headers=auth)).json() == []


async def test_chatlab_jsonl_types_and_unknown_date():
    import io
    from zoneinfo import ZoneInfo

    from app.ingestion.conversations.archive import parse

    data = [
        {
            "_type": "header",
            "chatlab": {"version": "0.0.2"},
            "meta": {"type": "group", "platform": "wechat", "name": "合成群聊", "groupId": "g"},
        },
        {"_type": "message", "sender": "u", "accountName": "昵称", "type": 25, "content": "引用"},
        {
            "_type": "message",
            "sender": "v",
            "accountName": "昵称",
            "type": 0,
            "timestamp": 1781923500,
            "content": "相同短句",
        },
        {
            "_type": "message",
            "sender": "v",
            "accountName": "昵称",
            "type": 0,
            "timestamp": 1781923500,
            "content": "相同短句",
        },
    ]
    stream = io.BytesIO("\n".join(map(json.dumps, data)).encode())
    session = parse("chat.jsonl", stream, ZoneInfo("Asia/Shanghai"))[0]
    assert session.kind == "group" and session.participants == {"u": "昵称", "v": "昵称"}
    assert session.messages[0].instant is None and session.messages[0].kind == "reply"
    assert session.messages[1].instant == datetime.fromtimestamp(1781923500, UTC)
    assert session.messages[1].key != session.messages[2].key


async def test_analysis_pause_limit_and_invalid_citation(client, executor, monkeypatch):
    auth = await owner(client)
    await import_archive(client, auth, await scan_archive(client, auth))
    session = (await client.get(ROOT + "/conversations", headers=auth)).json()[0]
    message_id, task_id = await begin_run(client, auth, session["id"])
    task = f"{ROOT}/analysis/runs/{task_id}"
    paused = await client.post(task + "/pause", headers=auth)
    assert paused.status_code == 200 and paused.json()["status"] == "paused"
    assert not await chat_analysis.process_one(executor)
    resumed = await client.post(task + "/resume", headers=auth)
    assert resumed.status_code == 200 and resumed.json()["status"] == "queued"

    class InvalidProvider:
        async def generate_json_with_usage(self, *, before_dispatch, **kwargs):
            await before_dispatch()
            return {
                "candidates": [
                    {"kind": "preference", "message_id": message_id, "quote": "不存在的引文"}
                ],
            }, {"input_tokens": 80, "output_tokens": 25}

    monkeypatch.setattr(gateway, "_provider", lambda _: InvalidProvider())
    assert await chat_analysis.process_one(executor)
    failed = (await client.get(task, headers=auth)).json()
    assert failed["status"] == "failed" and failed["charged"] == 105
    assert (await client.get(ROOT + "/insights", headers=auth)).json() == []
    retried = await client.post(task + "/retry", headers=auth)
    assert retried.status_code == 200 and retried.json()["status"] == "queued"
    cancelled = await client.post(task + "/cancel", headers=auth)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"


async def test_message_cursor_and_equal_timestamp_are_stable(client):
    auth = await owner(client)
    await import_archive(client, auth, await scan_archive(client, auth))
    session = (await client.get(ROOT + "/conversations", headers=auth)).json()[0]
    route = f"{ROOT}/conversations/{session['id']}/messages"
    cursor = None
    seen = set()
    for index in range(3):
        page = await client.get(
            route,
            headers=auth,
            params={
                "limit": 1,
                **({"cursor": cursor} if cursor else {}),
            },
        )
        assert page.status_code == 200, page.text
        assert page.json()["items"][0]["id"] not in seen
        seen.add(page.json()["items"][0]["id"])
        cursor = page.json()["next_cursor"]
        assert bool(cursor) == (index < 2)


async def test_lifelens_explicit_identity_from_file_still_requires_confirmation(client):
    auth = await owner(client)
    rows = [
        {"type": "manifest", "schema": "lifelens-conversation-v1", "platform": "wechat"},
        {"type": "participant", "id": "possibly-self", "display_name": "同昵称", "is_self": True},
        {"type": "conversation", "id": "c", "kind": "direct", "title": "跨应用资料"},
        {
            "type": "message",
            "id": "1",
            "conversation_id": "c",
            "sender_id": "possibly-self",
            "message_type": "text",
            "text": "文件中的自称不构成授权",
        },
    ]
    result = await client.post(
        ROOT + "/conversations/scan",
        headers=auth,
        files={
            "files": ("sample.jsonl", "\n".join(map(json.dumps, rows)), "application/json"),
        },
        data={"account": "test", "time_zone": "Asia/Shanghai"},
    )
    assert result.status_code == 200, result.text
    scan = result.json()["id"]
    options = await client.get(f"{ROOT}/conversations/scans/{scan}/sessions", headers=auth)
    await import_archive(
        client,
        auth,
        {
            "scan_id": scan,
            "sessions": [options.json()["items"][0]["key"]],
            "include_undated": True,
        },
    )
    sessions = await client.get(ROOT + "/conversations", headers=auth)
    assert sessions.json()[0]["self_confirmed"] is False


async def test_goal_projection_requires_planning_authority_and_tracks_source(
    client,
    executor,
    monkeypatch,
):
    auth = await owner(client)
    source = await import_archive(client, auth, await scan_archive(client, auth))
    session = (await client.get(ROOT + "/conversations", headers=auth)).json()[0]
    message_id, _ = await begin_run(client, auth, session["id"])

    class Provider:
        async def generate_json_with_usage(self, *, before_dispatch, **kwargs):
            await before_dispatch()
            return {
                "candidates": [
                    {"kind": "goal", "message_id": message_id, "quote": "我喜欢早晨学习。"}
                ],
            }, {"input_tokens": 60, "output_tokens": 30}

    monkeypatch.setattr(gateway, "_provider", lambda _: Provider())
    assert await chat_analysis.process_one(executor)
    item = (await client.get(ROOT + "/insights", headers=auth)).json()[0]
    route = f"{ROOT}/insights/{item['id']}"
    data = {"revision": 1, "kind": "goal", "title": "完成一份早间学习计划"}
    early = await client.post(route + "/projection", headers=auth, json=data)
    assert early.status_code == 409
    reviewed = await client.post(
        route + "/decision",
        headers=auth,
        json={
            "revision": 1,
            "status": "confirmed",
            "purposes": ["planning"],
            "statement": "我想制定一份早晨学习计划。",
        },
    )
    assert reviewed.status_code == 200, reviewed.text
    data["revision"] = reviewed.json()["revision"]
    projected = await client.post(route + "/projection", headers=auth, json=data)
    assert projected.status_code == 200, projected.text
    goals = (await client.get(ROOT + "/goals", headers=auth)).json()
    assert goals[0]["id"] == projected.json()["id"] and goals[0]["status"] == "draft"
    await client.delete(f"{ROOT}/conversations/imports/{source['id']}", headers=auth)
    assert (await client.get(ROOT + "/goals", headers=auth)).json() == []


async def test_literal_stance_check_and_sentence_boundary():
    assert chat_analysis._quote_context("我不喜欢这个计划。", "喜欢这个计划。") is None
    assert chat_analysis._quote_context("另一次谈话。 我喜欢跑步。", "我喜欢跑步。") == 7
    positive = chat_analysis._preference_stance("preference", "我喜欢跑步。")
    negative = chat_analysis._preference_stance("preference", "我不喜欢跑步。")
    assert positive[0] == negative[0] and positive[1] != negative[1]


async def test_topic_stance_and_support_check_are_conservative():
    from app.services import personal_reflection as reflection

    intent = chat_analysis._preference_stance("goal", "我想上午处理复杂的事情。")
    constraint = chat_analysis._preference_stance("constraint", "我无法上午处理复杂的事情。")
    assert intent[0] == constraint[0] and intent[1] != constraint[1]
    interest = chat_analysis._preference_stance("interest", "我对天文摄影很感兴趣。")
    assert interest[0] and interest[1] == "positive"
    assert chat_analysis._preference_stance("experience", "我参加了读书会。") == (None, None)
    assert "待核对" in chat_analysis._support_limitation("experience", "我更喜欢上午学习。")
    assert "待核对" not in chat_analysis._support_limitation("preference", "我更喜欢上午学习。")
    assert reflection._review_claim_ids({"chat_insights": [{"claim_id": "claim-1"}]}) == {"claim-1"}


async def test_related_surfaces_conflicting_open_topics_across_kinds(client, executor, monkeypatch):
    csv = (
        "conversation_id,title,kind,message_id,sender_id,sender_name,occurred_at,message_type,text\n"
        "direct-1,时段,direct,m1,self,我,2026-06-20T09:05:00+08:00,text,我想上午处理复杂的事情。\n"
        "direct-1,时段,direct,m2,self,我,2026-06-20T15:05:00+08:00,text,我无法上午处理复杂的事情。\n"
    )
    auth = await owner(client)
    await import_archive(client, auth, await scan_archive(client, auth, csv=csv, selection="时段"))
    session = (await client.get(ROOT + "/conversations", headers=auth)).json()[0]
    listed = await client.get(f"{ROOT}/conversations/{session['id']}/messages", headers=auth)
    messages = listed.json()["items"]
    assert len(messages) == 2
    selected = {"session_id": session["id"], "time_zone": "Asia/Shanghai", "budget": 12_000}
    preview = await client.post(ROOT + "/analysis/preview", headers=auth, json=selected)
    assert preview.status_code == 200, preview.text
    started = await client.post(ROOT + "/analysis/runs", headers=auth, json={
        "selection": selected, "confirmed": True, "request_key": str(uuid4()),
        "fingerprint": preview.json()["fingerprint"],
    })
    assert started.status_code == 201, started.text
    class Provider:
        async def generate_json_with_usage(self, *, before_dispatch, messages, **kwargs):
            await before_dispatch()
            sources = json.loads(messages[1]["content"])
            candidates = [
                {"kind": "goal" if "我想" in item["text"] else "constraint",
                 "message_id": item["id"], "quote": item["text"]}
                for item in sources
            ]
            return {"candidates": candidates}, {"input_tokens": 80, "output_tokens": 30}

    monkeypatch.setattr(gateway, "_provider", lambda _: Provider())
    # The unified kernel validates one whole authorized unit: both messages
    # are consumed in a single worker pass, not one pass per legacy shard.
    assert await chat_analysis.process_one(executor)
    insights = (await client.get(ROOT + "/insights", headers=auth)).json()
    assert len(insights) == 2
    assert {item["kind"] for item in insights} == {"goal", "fact"}
    for item in insights:
        related = (await client.get(f"{ROOT}/insights/{item['id']}/related", headers=auth)).json()
        assert [row["kind"] for row in related if "kind" in row] or related
        assert any(row["id"] != item["id"] for row in related)


async def test_review_links_confirmed_exportable_chat_insight(client, executor, monkeypatch):
    auth = await owner(client)
    await import_archive(client, auth, await scan_archive(client, auth))
    session = (await client.get(ROOT + "/conversations", headers=auth)).json()[0]
    message_id, _ = await begin_run(client, auth, session["id"])

    class Provider:
        async def generate_json_with_usage(self, *, before_dispatch, **kwargs):
            await before_dispatch()
            return {"candidates": [{
                "kind": "preference", "message_id": message_id,
                "quote": "我喜欢早晨学习。",
            }]}, {"input_tokens": 80, "output_tokens": 25}

    monkeypatch.setattr(gateway, "_provider", lambda _: Provider())
    assert await chat_analysis.process_one(executor)
    insight = (await client.get(ROOT + "/insights", headers=auth)).json()[0]
    confirmed = await client.post(f"{ROOT}/insights/{insight['id']}/decision", headers=auth, json={
        "revision": 1, "status": "confirmed", "purposes": ["self", "export"],
    })
    assert confirmed.status_code == 200, confirmed.text
    review = await client.post(ROOT + "/reviews", headers=auth, json={
        "request_key": str(uuid4()), "period_type": "week", "period_start": "2026-06-15",
        "findings": "本周确认了一条聊天认知。",
    })
    assert review.status_code == 201, review.text
    snapshot = review.json()["input_snapshot"]
    assert [item["statement"] for item in snapshot["chat_insights"]] == ["我喜欢早晨学习。"]
    assert snapshot["chat_insights"][0]["claim_id"]
