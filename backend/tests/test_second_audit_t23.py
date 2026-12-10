"""Second audit T23 regressions: source correction and model task recovery."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest

from app.core.config import get_settings
from app.schemas.personal_interview import InterviewInput
from app.schemas.personal_reflection import ArtifactGenerate
from app.services import personal_interview as interviews
from app.services import personal_model as model
from app.services import personal_profile as profile
from app.services import personal_reflection as reflection

PERSONAL = "/api/v1/personal"
MODEL = PERSONAL + "/model-tasks"


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "second-audit-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "second-audit-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        env.setenv("AI_PROVIDER", "local")
        env.setenv("AI_BASE_URL", "http://127.0.0.1:19879/v1")
        env.setenv("AI_MODEL", "second-audit-model")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


@pytest.fixture
def model_output(monkeypatch):
    output = {}
    calls = []

    async def send(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps(output, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 30, "completion_tokens": 8},
        })

    original = model.consent._provider

    def controlled(target):
        provider = original(target)
        provider.transport = httpx.MockTransport(send)
        return provider

    monkeypatch.setattr(model.consent, "_provider", controlled)
    return output, calls


async def register(client, user_id):
    response = await client.post(
        "/api/v1/auth/register", json={"user_id": user_id, "name": "T23"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


async def grant(client, owner, selection):
    preview = await client.post(f"{MODEL}/preview", headers=owner, json=selection)
    assert preview.status_code == 200, preview.text
    response = await client.post(MODEL, headers=owner, json={
        "selection": selection, "request_key": str(uuid4()), "confirmed": True,
        "fingerprint": preview.json()["fingerprint"],
    })
    assert response.status_code == 200, response.text
    return f"{MODEL}/{response.json()['id']}"


@pytest.mark.asyncio
async def test_ordinary_answer_edit_marks_sources_stale_without_deleting_results(
    session_factory,
):
    """S10/Q17: answer correction keeps independently confirmed derived facts."""
    from app.models.personal_planning import PersonalDecisionModelTask
    from app.runtime.agent import personal_tools
    from app.schemas.career_documents import DossierEntry, DossierWrite
    from app.schemas.personal_planning import GoalInput
    from app.schemas.personal_reflection import ArtifactGenerate, ContextSelection
    from app.security.auth import Principal
    from app.services import career_documents as career
    from app.services import personal_planning as planning
    from app.services import personal_reflection as reflection
    from app.services import personal_source_review as source_review

    async with session_factory() as session:
        interview = await interviews.create_interview(session, "owner", InterviewInput(
            request_key=uuid4(), topic="学习偏好", questions=["怎样学更稳？"],
        ))
        question_id = interview.questions[0].id
        await interviews.answer_question(session, "owner", interview.id, type("Data", (), {
            "request_key": uuid4(), "revision": interview.revision,
            "question_id": question_id, "answer": "先看实例", "skipped": False,
        })())
        goal = await planning.create_goal(session, "owner", GoalInput(
            request_key=uuid4(), title="按实例学习", domain="personal", priority=1,
            success_criteria="完成一次实例练习",
        ))
        entry = DossierEntry(id=uuid4(), title="旧合成职业经历", section="project")
        dossier = await career.write_dossier(
            session, Principal("owner", None, ()),
            DossierWrite(expected_revision=0, entries=[entry]),
        )
        claim = await profile.create_claim(session, "owner", {
            "subject_key": "preferences.learning_method", "kind": "preference",
            "value": {"text": "偏好实例学习"},
            "source_refs": [f"interview:{interview.id}:{question_id}"],
        }, approved=True)
        session.add(PersonalDecisionModelTask(
            user_id="owner", id=str(uuid4()), actor_token_id="token",
            decision_id=interview.id, decision_revision=1,
            operation="interview_extract", fingerprint="0" * 64,
            authorization={"applied_targets": [{
                "kind": "goal", "id": goal.id, "source_item": question_id,
            }, {
                "kind": "career", "id": str(entry.id), "source_item": question_id,
            }]}, status="applied", created_at=claim.recorded_at,
            expires_at=claim.recorded_at,
        ))
        await session.flush()
        current = await interviews.read_interview(session, "owner", interview.id)
        await interviews.answer_question(session, "owner", interview.id, type("Data", (), {
            "request_key": uuid4(), "revision": current.revision,
            "question_id": question_id, "answer": "先读概念", "skipped": False,
        })())
        await session.commit()

        assert (await planning.read_goal(session, "owner", goal.id)).title == "按实例学习"
        updated_claim = await profile.read_claim(session, "owner", claim.id)
        assert updated_claim.approval_status == "proposed"
        task = (await session.scalars(
            __import__("sqlalchemy").select(PersonalDecisionModelTask)
        )).one()
        assert task.authorization["applied_targets"][0]["source_status"] == "stale"
        with pytest.raises(ValueError, match="重新核对"):
            await personal_tools.list_personal_goals(
                session, "owner", {"goal_ids": [goal.id]}, None,
            )
        assert (await personal_tools.search_personal_sources(
            session, "owner", {"source_types": ["goal"], "query": "实例"}, None,
        ))["total"] == 0
        with pytest.raises(reflection.ReflectionConflict, match="待复核"):
            await reflection.preview_context_pack(
                session, "owner", ContextSelection(goal_ids=[goal.id]),
            )
        artifact = await reflection.generate_artifact(session, "owner", ArtifactGenerate(
            request_key=uuid4(), artifact_type="life_plan", title="复核中的规划报告",
        ))
        assert "按实例学习" not in artifact.content["markdown"]
        pending = await source_review.pending_items(session, "owner")
        reviews = {item["kind"]: item for item in pending}
        assert set(reviews) == {"goal", "career"}
        assert await source_review.pending_items(session, "other") == []
        assert await source_review.pending_projection_ids(session, "owner")
        assert career.dossier_view(dossier)["entries"][0]["title"] == entry.title
        with pytest.raises(ValueError, match="重新核对"):
            await personal_tools.read_career_entries(
                session, "owner", {"career_entry_ids": [str(entry.id)]}, None,
            )
        review = reviews["goal"]
        with pytest.raises(ValueError, match="重新读取"):
            await source_review.confirm(session, "owner", "goal", goal.id, "0" * 64, goal.revision)
        await source_review.confirm(
            session, "owner", "goal", goal.id, review["token"], goal.revision,
        )
        assert (await personal_tools.list_personal_goals(
            session, "owner", {"goal_ids": [goal.id]}, None,
        ))["goals"][0]["title"] == goal.title


@pytest.mark.asyncio
async def test_import_extraction_result_can_be_recovered(client, private_desktop, model_output):
    """S15/Q19: completed extraction survives refresh without a second model call."""
    output, calls = model_output
    owner = await register(client, "second-audit-owner")
    imported = await client.post(f"{PERSONAL}/imports", headers={
        **owner, "Idempotency-Key": str(uuid4()),
    }, json={"filename": "notes.md", "content": "用户：我倾向于先做小实验"})
    assert imported.status_code in (200, 201), imported.text
    batch = imported.json()["batch"]
    messages = await client.get(
        f"{PERSONAL}/model-imports/{batch['id']}/messages?offset=0&limit=10", headers=owner,
    )
    message_id = messages.json()["items"][0]["id"]
    selection = {
        "operation": "import_extract", "source_id": batch["id"],
        "message_ids": [message_id],
    }
    task = await grant(client, owner, selection)
    output.update(candidates=[{
        "source_id": message_id, "quote": "我倾向于先做小实验",
        "text": "倾向小步实验", "kind": "preference", "uncertainty": "",
    }])
    executed = await client.post(f"{task}/run", headers=owner)
    assert executed.status_code == 200, executed.text
    recovered = await client.get(task, headers=owner)
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["result"] == executed.json()["result"]
    assert len(calls) == 1


async def test_extraction_approval_persists_validity_privacy_and_allowed_purpose(
    client, private_desktop, model_output,
):
    output, calls = model_output
    owner = await register(client, "second-audit-owner")
    imported = await client.post(f"{PERSONAL}/imports", headers={
        **owner, "Idempotency-Key": str(uuid4()),
    }, json={"filename": "notes.md", "content": "用户：我倾向于先做小实验"})
    batch_id = imported.json()["batch"]["id"]
    messages = await client.get(f"{PERSONAL}/model-imports/{batch_id}/messages", headers=owner)
    message_id = messages.json()["items"][0]["id"]
    task = await grant(client, owner, {
        "operation": "import_extract", "source_id": batch_id, "message_ids": [message_id],
    })
    output.update(candidates=[{
        "source_id": message_id, "quote": "我倾向于先做小实验", "text": "倾向小步实验",
        "kind": "preference", "uncertainty": "待本人核对",
    }])
    extraction = (await client.post(f"{task}/run", headers=owner)).json()["result"]
    metadata = {
        "subject_key": "custom.planning.experiment", "kind": "hypothesis",
        "valid_from": "2000-01-01", "valid_to": "2100-01-01", "date_precision": "month",
        "privacy_scope": "personal", "allowed_purposes": ["planning"],
    }
    approval = {"index": 0, "text": "工作假设：先做小实验", "claim": metadata}
    for invalid in ({"valid_to": "2000-01-01"}, {"privacy_scope": "sensitive"}):
        rejected = await client.post(f"{task}/extraction", headers=owner, json={
            "result": extraction, "selected": [{**approval, "claim": {**metadata, **invalid}}],
        })
        assert rejected.status_code in {409, 422}, rejected.text
    confirmed = await client.post(f"{task}/extraction", headers=owner, json={
        "result": extraction, "selected": [approval],
    })
    assert confirmed.status_code == 200, confirmed.text
    claim_id = confirmed.json()[0]["id"]
    detail = await client.get(f"{PERSONAL}/profile/claims/{claim_id}", headers=owner)
    assert {key: detail.json()[key] for key in metadata} == metadata
    assert f"import-item:{batch_id}:{message_id}" in detail.json()["source_refs"]
    assert any(ref.startswith("finding:") for ref in detail.json()["source_refs"])
    for purpose, allowed in (("self", False), ("planning", True), ("export", False)):
        found = await client.get(f"{PERSONAL}/profile/context", headers=owner, params={
            "purpose": purpose, "valid_at": "2026-06-01",
        })
        assert (claim_id in {claim["id"] for claim in found.json()["claims"]}) is allowed
    selection = {"operation": "personal_briefing", "week": "2026-11-30", "claim_ids": [claim_id]}
    assert (await client.post(f"{MODEL}/preview", headers=owner, json=selection)).status_code == 404
    goal = await client.post(f"{PERSONAL}/goals", headers=owner, json={
        "request_key": str(uuid4()), "title": "Synthetic goal", "domain": "personal", "priority": 1,
    })
    plan = await client.post(f"{MODEL}/preview", headers=owner, json={
        **selection, "operation": "plan_options", "goal_ids": [goal.json()["id"]],
    })
    assert plan.status_code == 200, plan.text
    source = plan.json()["inputs"]["claims"][0]
    assert source["kind"] == "hypothesis" and source["value"] == {"text": approval["text"]}
    assert len(calls) == 1


async def test_context_cursor_rejects_changed_profile_and_budget(session_factory):
    async with session_factory() as db:
        for index in range(3):
            await profile.create_claim(db, "owner", {
                "subject_key": f"custom.example.{index}", "kind": "preference",
                "value": {"text": "x" * 100},
            }, approved=True)
        await db.commit()
        page = await profile.context_view(db, "owner", "planning", None, None, 500)
        assert len(page.claims) == 1 and page.cursor
        following = await profile.context_view(
            db, "owner", "planning", None, None, 500, page.cursor,
        )
        assert following.claims[0].id != page.claims[0].id
        with pytest.raises(profile.ClaimError):
            await profile.context_view(db, "owner", "planning", None, None, 800, page.cursor)
        await profile.create_claim(db, "owner", {
            "subject_key": "custom.example.later", "kind": "preference",
            "value": {"text": "new eligible claim"},
        }, approved=True)
        await db.commit()
        with pytest.raises(profile.ClaimError, match="已变化"):
            await profile.context_view(db, "owner", "planning", None, None, 500, page.cursor)


async def test_personal_manual_keeps_local_only_claims_out_of_export(session_factory):
    async with session_factory() as db:
        local_only = []
        for text, scope, purposes in (
            ("Exportable hypothesis", "personal", ["export"]),
            ("Private reflection", "sensitive", []),
            ("Planning-only note", "personal", ["planning"]),
        ):
            claim = await profile.create_claim(db, "owner", {
                "subject_key": "custom.example.manual", "kind": "hypothesis",
                "value": {"text": text},
                "privacy_scope": scope, "allowed_purposes": purposes,
            }, approved=True)
            if "export" not in purposes:
                local_only.append(claim.id)
        artifact = await reflection.generate_artifact(db, "owner", ArtifactGenerate(
            request_key=uuid4(), artifact_type="personal_manual", title="Synthetic manual",
        ))
        markdown, _ = reflection.render_artifact(artifact, "md")
        assert markdown.count("Exportable hypothesis") == 1 and "假设" in markdown
        assert "Private reflection" not in markdown and "Planning-only note" not in markdown
        await reflection.check_artifact_export(db, "owner", artifact)
        legacy = artifact.model_copy(update={"source_refs": [*artifact.source_refs, *local_only]})
        with pytest.raises(reflection.ReflectionConflict, match="重新生成"):
            await reflection.check_artifact_export(db, "owner", legacy)


async def test_partial_candidate_approval_restores_receipts_and_retries_once(
    client, private_desktop, model_output,
):
    output, calls = model_output
    owner = await register(client, "second-audit-owner")
    imported = await client.post(f"{PERSONAL}/imports", headers={
        **owner, "Idempotency-Key": str(uuid4()),
    }, json={"filename": "notes.md", "content": "用户：先做实验，再记结果"})
    batch_id = imported.json()["batch"]["id"]
    messages = await client.get(f"{PERSONAL}/model-imports/{batch_id}/messages", headers=owner)
    message_id = messages.json()["items"][0]["id"]
    task = await grant(client, owner, {
        "operation": "import_extract", "source_id": batch_id, "message_ids": [message_id],
    })
    output.update(candidates=[{
        "source_id": message_id, "quote": quote, "text": quote, "kind": "preference",
    } for quote in ("先做实验", "再记结果")])
    execution = await client.post(f"{task}/run", headers=owner)
    assert execution.status_code == 200, execution.text
    extraction = execution.json()["result"]
    first = {"index": 0, "text": "实验先行"}
    saved = await client.post(f"{task}/extraction", headers=owner, json={
        "result": extraction, "selected": [first],
    })
    assert saved.status_code == 200, saved.text
    retry = await client.post(f"{task}/extraction", headers=owner, json={
        "result": extraction, "selected": [first],
    })
    assert retry.status_code == 200 and retry.json() == saved.json(), retry.text
    recovered = (await client.get(task, headers=owner)).json()
    assert recovered["status"] == "completed"
    assert recovered["adopted_candidates"] == saved.json()
    assert recovered["result"] == extraction
    changed = await client.post(f"{task}/extraction", headers=owner, json={
        "result": extraction, "selected": [{**first, "text": "不同的确认文字"}],
    })
    assert changed.status_code == 409
    second = await client.post(f"{task}/extraction", headers=owner, json={
        "result": extraction, "selected": [{"index": 1, "text": "保留记录"}],
    })
    assert second.status_code == 200, second.text
    recovered = (await client.get(task, headers=owner)).json()
    assert recovered["status"] == "applied" and "result" not in recovered
    assert [item["index"] for item in recovered["adopted_candidates"]] == [0, 1]
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_revoked_task_clears_recoverable_result(client, private_desktop, model_output):
    """S15: revoking a model grant removes saved private results."""
    output, calls = model_output
    owner = await register(client, "second-audit-owner")
    imported = await client.post(f"{PERSONAL}/imports", headers={
        **owner, "Idempotency-Key": str(uuid4()),
    }, json={"filename": "notes.md", "content": "用户：我正在练习复盘"})
    batch = imported.json()["batch"]
    messages = await client.get(
        f"{PERSONAL}/model-imports/{batch['id']}/messages?offset=0&limit=10", headers=owner,
    )
    message_id = messages.json()["items"][0]["id"]
    selection = {
        "operation": "import_extract", "source_id": batch["id"],
        "message_ids": [message_id],
    }
    task = await grant(client, owner, selection)
    output.update(candidates=[{
        "source_id": message_id, "quote": "正在练习复盘", "text": "重视复盘",
        "kind": "preference", "uncertainty": "",
    }])
    assert (await client.post(f"{task}/run", headers=owner)).status_code == 200
    assert (await client.post(f"{task}/revoke", headers=owner)).status_code == 200
    recovered = await client.get(task, headers=owner)
    assert recovered.status_code == 404 or "result" not in recovered.json()


async def test_large_import_keeps_all_messages_retries_and_can_select_from_tail(
    client, private_desktop, model_output,
):
    output, calls = model_output
    owner = await register(client, "second-audit-owner")
    start = datetime(2025, 1, 1, tzinfo=UTC)
    data = {"filename": "history.json", "content": json.dumps({"messages": [
        {"id": f"history-{index}", "role": "user", "content": f"History note {index:05d}",
         "create_time": (start + timedelta(minutes=index)).isoformat()}
        for index in range(10_000)
    ]})}
    preview = await client.post(f"{PERSONAL}/imports/preview", headers=owner, json=data)
    assert preview.status_code == 200, preview.text
    assert preview.json()["message_count"] == 10_000
    assert len(preview.json()["messages"]) == 100
    headers = {**owner, "Idempotency-Key": str(uuid4())}
    payload = {**data, "create_proposals": False}
    imported = await client.post(f"{PERSONAL}/imports", headers=headers, json=payload)
    assert imported.status_code == 201, imported.text
    assert imported.json()["saved_messages"] == 10_000
    batch_id = imported.json()["batch"]["id"]
    retry = await client.post(f"{PERSONAL}/imports", headers=headers, json=payload)
    assert retry.json()["batch"]["id"] == batch_id and retry.json()["saved_messages"] == 0
    tail = await client.get(f"{PERSONAL}/model-imports/{batch_id}/messages", headers=owner, params={
        "offset": 9999, "limit": 1,
    })
    assert tail.json()["next_offset"] is None
    item = tail.json()["items"][0]
    assert item["content"] == "History note 09999" and not calls
    task = await grant(client, owner, {
        "operation": "import_extract", "source_id": batch_id, "message_ids": [item["id"]],
    })
    output.update(candidates=[])
    assert (await client.post(f"{task}/run", headers=owner)).status_code == 200
    assert len(json.loads(calls[0]["messages"][-1]["content"])["items"]) == 1
    over_limit = json.loads(data["content"])
    over_limit["messages"].append({"id": "overflow", "role": "user", "content": "Excess message"})
    rejected = await client.post(f"{PERSONAL}/imports", headers={
        **owner, "Idempotency-Key": str(uuid4()),
    }, json={**payload, "content": json.dumps(over_limit)})
    assert rejected.status_code == 409
    batches = await client.get(f"{PERSONAL}/imports", headers=owner)
    assert [item["id"] for item in batches.json()] == [batch_id]
