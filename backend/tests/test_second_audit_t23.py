"""Second audit T23 regressions: source correction and model task recovery."""

import json
from uuid import uuid4

import httpx
import pytest

from app.core.config import get_settings
from app.schemas.personal_interview import InterviewInput
from app.services import personal_interview as interviews
from app.services import personal_model as model
from app.services import personal_profile as profile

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
    from app.schemas.personal_planning import GoalInput
    from app.services import personal_planning as planning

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
