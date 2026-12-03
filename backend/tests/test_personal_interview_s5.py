import uuid

import pytest

from app.core.config import get_settings
from app.models.personal_interview import PersonalInterview
from app.schemas.personal_interview import InterviewInput
from app.services import personal_interview as interviews

INTERVIEWS = "/api/v1/personal/interviews"


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "interview-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-s5-interview-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def register(client, user_id):
    result = await client.post(
        "/api/v1/auth/register",
        json={"user_id": user_id, "name": "S5 interview owner"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


def key():
    return str(uuid.uuid4())


async def test_interview_skip_pause_resume_and_owner_isolation(client, private_desktop):
    owner = await register(client, "interview-owner")
    other = await register(client, "interview-other")
    create_key = key()
    created = await client.post(INTERVIEWS, headers=owner, json={
        "request_key": create_key, "topic": "职业方向",
        "questions": ["最近在做什么？", "有哪些限制？", "希望达成什么？"],
    })
    assert created.status_code == 201, created.text
    session = created.json()
    assert session["status"] == "active"
    assert len(session["questions"]) == 3

    duplicate = await client.post(INTERVIEWS, headers=owner, json={
        "request_key": create_key, "topic": "职业方向",
        "questions": ["最近在做什么？", "有哪些限制？", "希望达成什么？"],
    })
    assert duplicate.status_code == 201 and duplicate.json()["id"] == session["id"]

    answer_input = {
        "request_key": key(), "revision": session["revision"],
        "question_id": session["questions"][0]["id"], "answer": "在完成一个项目",
    }
    answer_url = f"{INTERVIEWS}/{session['id']}/answer"
    answered = await client.post(answer_url, headers=owner, json=answer_input)
    assert answered.status_code == 200, answered.text
    assert answered.json()["revision"] == 2
    assert answered.json()["answered_count"] == 1

    skipped = await client.post(f"{INTERVIEWS}/{session['id']}/answer", headers=owner, json={
        "request_key": key(), "revision": 2,
        "question_id": session["questions"][1]["id"], "skipped": True,
    })
    assert skipped.status_code == 200, skipped.text
    assert skipped.json()["revision"] == 3
    assert skipped.json()["skipped_count"] == 1
    assert skipped.json()["remaining_count"] == 1
    retry = await client.post(answer_url, headers=owner, json=answer_input)
    assert retry.status_code == 200 and retry.json()["revision"] == 3
    misused_key = await client.post(answer_url, headers=owner, json={
        **answer_input, "question_id": session["questions"][2]["id"], "revision": 3,
    })
    assert misused_key.status_code == 409

    stale = await client.post(f"{INTERVIEWS}/{session['id']}/answer", headers=owner, json={
        "request_key": key(), "revision": 2,
        "question_id": session["questions"][2]["id"], "answer": "稳定收入",
    })
    assert stale.status_code == 409

    paused = await client.post(f"{INTERVIEWS}/{session['id']}/status", headers=owner, json={
        "revision": 3, "status": "paused",
    })
    assert paused.status_code == 200 and paused.json()["status"] == "paused"
    paused_write = await client.post(answer_url, headers=owner, json={
        **answer_input, "request_key": key(), "revision": 4, "answer": "暂停期间的编辑",
    })
    assert paused_write.status_code == 409
    resumed = await client.post(f"{INTERVIEWS}/{session['id']}/status", headers=owner, json={
        "revision": 4, "status": "active",
    })
    assert resumed.status_code == 200, resumed.text
    stored = resumed.json()
    assert stored["questions"][0]["answer"] == "在完成一个项目"
    assert stored["questions"][1]["skipped"] is True
    assert stored["remaining_count"] == 1

    finished = await client.post(f"{INTERVIEWS}/{session['id']}/status", headers=owner, json={
        "revision": 5, "status": "completed",
    })
    assert finished.status_code == 200
    locked = await client.post(f"{INTERVIEWS}/{session['id']}/answer", headers=owner, json={
        "request_key": key(), "revision": 6,
        "question_id": session["questions"][2]["id"], "answer": "稳定收入",
    })
    assert locked.status_code == 409

    assert (await client.get(f"{INTERVIEWS}/{session['id']}", headers=other)).status_code == 404
    mine = await client.get(INTERVIEWS, headers=owner)
    assert [item["id"] for item in mine.json()] == [session["id"]]
    assert (await client.get(INTERVIEWS, headers=other)).json() == []


async def test_interview_export_and_purge(session_factory):
    user_id = "interview-owner"
    async with session_factory() as db:
        row = await interviews.create_interview(db, user_id, InterviewInput(
            request_key=uuid.uuid4(), topic="生活节奏",
            questions=["目前最想调整什么？"],
        ))
        await db.commit()
        exported = await interviews.export_interview_data(db, user_id)
        assert len(exported) == 1 and exported[0]["id"] == row.id
        await interviews.forget_interview(db, user_id, row.id, row.revision)
        await db.commit()
        assert await interviews.export_interview_data(db, user_id) == []
        tombstone = await db.get(PersonalInterview, row.id)
        assert tombstone.deleted_at is not None
        assert (tombstone.topic, tombstone.questions, tombstone.answers) == ("", [], {})
        await interviews.purge_interviews(db, user_id)
        await db.commit()
        assert await db.get(PersonalInterview, row.id) is None


async def test_interview_delete_scrubs_answers_and_blocks_old_create_retry(client, private_desktop):
    owner = await register(client, "interview-owner")
    other = await register(client, "interview-other")
    payload = {"request_key": key(), "topic": "合成隐私访谈", "questions": ["合成问题？"]}
    created = (await client.post(INTERVIEWS, headers=owner, json=payload)).json()
    url = f"{INTERVIEWS}/{created['id']}"
    answered = await client.post(f"{url}/answer", headers=owner, json={
        "request_key": key(), "revision": 1,
        "question_id": created["questions"][0]["id"], "answer": "合成的私人回答",
    })
    assert answered.status_code == 200
    assert (await client.delete(f"{url}?revision=2", headers=other)).status_code == 404
    assert (await client.delete(f"{url}?revision=1", headers=owner)).status_code == 409
    removed = await client.delete(f"{url}?revision=2", headers=owner)
    assert removed.status_code == 204 and removed.headers["cache-control"] == "no-store"
    assert (await client.get(url, headers=owner)).status_code == 404
    assert (await client.get(INTERVIEWS, headers=owner)).json() == []
    assert (await client.post(INTERVIEWS, headers=owner, json=payload)).status_code == 409
    archive = await client.get("/api/v1/privacy/interview-owner/export", headers=owner)
    assert archive.status_code == 200
    assert archive.json()["personal_interviews"] == []
