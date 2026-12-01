"""HY4-C: saved JDs and learning progress cannot manufacture capability facts."""

from app.models.learning import LearningProgress, SavedJob
from app.security import Principal
from app.services.privacy import delete_user_account, export_user_data


async def test_saved_jobs_dedupe_and_compare(client):
    user_id = "saved-jobs"
    payload = {"user_id": user_id, "title": "Agent 开发", "jd_text": "要求 Python、FastAPI。"}
    for _ in range(2):
        response = await client.post("/api/v1/saved-jobs", json=payload)
        assert response.status_code == 200, response.text
    listed = await client.get("/api/v1/saved-jobs", params={"user_id": user_id})
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    second = await client.post("/api/v1/saved-jobs", json={
        **payload, "title": "LLM 应用", "jd_text": "要求 RAG、Qdrant。",
    })
    assert second.status_code == 200
    compare = await client.get("/api/v1/saved-jobs/compare", params={"user_id": user_id})
    assert compare.status_code == 200
    assert compare.json()["count"] == 2
    assert "重复要求" in compare.json()["note"]


async def test_saved_job_comparison_uses_owned_current_analysis(client):
    user_id = "compare-analysis"
    qualification_jd = "招聘资格：已取得本科及以上学历。"
    skill_jd = "岗位必需条件：能使用 Python 独立完成开发。"
    ids = []
    for text in (qualification_jd, skill_jd):
        response = await client.post("/api/v1/saved-jobs", json={
            "user_id": user_id, "title": text, "jd_text": text,
        })
        assert response.is_success, response.text
        ids.append(response.json()["id"])
    response = await client.post("/api/v1/jobs/analyze", json={
        "user_id": "another-user", "title": "相同描述", "jd_text": qualification_jd,
    })
    assert response.is_success, response.text
    params = {"user_id": user_id, "ids": ids[::-1]}
    compare = await client.get("/api/v1/saved-jobs/compare", params=params)
    assert [row["id"] for row in compare.json()["jobs"]] == ids[::-1]
    assert all(row["analysis"] == {"freshness": "missing"} for row in compare.json()["jobs"])
    response = await client.post("/api/v1/evidence/text", json={
        "user_id": user_id, "content": "用 Python 开发工具。",
    })
    assert response.is_success, response.text
    response = await client.post(f"/api/v1/profiles/{user_id}/rebuild")
    assert response.is_success, response.text
    for text in (qualification_jd, skill_jd):
        response = await client.post("/api/v1/jobs/analyze", json={
            "user_id": user_id, "title": text, "jd_text": text,
        })
        assert response.is_success, response.text
    compare = await client.get("/api/v1/saved-jobs/compare", params=params)
    skill, qualification = [row["analysis"] for row in compare.json()["jobs"]]
    assert skill["freshness"] == qualification["freshness"] == "current"
    assert skill["skill_match_score"] is not None
    assert qualification["skill_match_score"] is None
    assert qualification["qualification_summary"]["required_unknown"] == 1
    response = await client.post("/api/v1/evidence/text", json={
        "user_id": user_id, "content": "后来增加了一段实习经历。",
    })
    assert response.is_success, response.text
    compare = await client.get("/api/v1/saved-jobs/compare", params=params)
    assert compare.json()["jobs"][0]["analysis"] == {"freshness": "stale"}
    assert compare.json()["jobs"][1]["analysis"]["freshness"] == "current"
    wrong_owner = await client.get("/api/v1/saved-jobs/compare", params={
        "ids": ids, "user_id": "another-user",
    })
    assert wrong_owner.status_code == 404
    duplicate_ids = await client.get("/api/v1/saved-jobs/compare", params={
        "ids": [ids[0], ids[0]], "user_id": user_id,
    })
    assert duplicate_ids.status_code == 422


async def test_saved_job_edit_keeps_the_original_analysis_and_rejects_old_revision(client):
    user_id = "saved-edit"
    old_text = "本科及以上学历，需提供毕业证明。"
    new_text = "硕士及以上学历，需提供毕业证明。"
    saved = await client.post("/api/v1/saved-jobs", json={
        "user_id": user_id, "title": "数据研究", "jd_text": old_text,
    })
    assert saved.is_success, saved.text
    row = saved.json()
    analysis = await client.post("/api/v1/jobs/analyze", json={
        "user_id": user_id, "title": row["title"], "jd_text": old_text,
    })
    assert analysis.is_success, analysis.text
    path = f"/api/v1/saved-jobs/{row['id']}"
    patch = {
        "user_id": user_id, "title": "研究主管", "jd_text": new_text,
        "revision": row["revision"], "notes": "已更新招聘资格",
    }
    assert (await client.put(path, json={**patch, "user_id": "other-user"})).status_code == 404
    edited = await client.put(path, json=patch)
    assert edited.is_success, edited.text
    assert edited.json()["revision"] != row["revision"]
    assert (await client.put(path, json=patch)).status_code == 409
    assert (await client.delete(path, params={"user_id": "other-user"})).status_code == 404
    page = await client.get("/api/v1/saved-jobs", params={"user_id": user_id, "q": "硕士"})
    assert [item["title"] for item in page.json()] == ["研究主管"]
    assert (await client.delete(path, params={"user_id": user_id})).is_success
    history = await client.get("/api/v1/jobs", params={"user_id": user_id, "q": "数据"})
    assert [item["id"] for item in history.json()["items"]] == [analysis.json()["id"]]
    detail = await client.get(f"/api/v1/jobs/{analysis.json()['id']}")
    assert detail.json()["jd_text"] == old_text


async def test_progress_only_links_existing_evidence(client):
    user_id = "progress-user"
    created = await client.post(
        "/api/v1/evidence/text",
        json={"user_id": user_id, "content": "我用 RAG 做过检索。"},
    )
    assert created.status_code == 201
    e_real = created.json()["items"][0]["id"]
    rebuilt = await client.post(f"/api/v1/profiles/{user_id}/rebuild")
    assert rebuilt.is_success
    analyzed = await client.post("/api/v1/jobs/analyze", json={
        "user_id": user_id, "title": "搜索开发", "jd_text": "岗位需要熟悉 RAG 检索应用方法。",
        "self_assessment": {"confirmed_gaps": ["RAG"]},
    })
    assert analyzed.is_success, analyzed.text
    plan_id = analyzed.json()["id"]
    plan_url = f"/api/v1/learning/plans/{plan_id}"

    response = await client.post(
        f"{plan_url}/progress",
        params={"user_id": user_id},
        json={"skill": "RAG", "stage": 1, "status": "待提交作品",
              "evidence_ids": [e_real], "actual_hours": 3, "expected_revision": 0},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "待提交作品"

    bad = await client.post(
        f"{plan_url}/progress",
        params={"user_id": user_id},
        json={"skill": "RAG", "stage": 1, "status": "已核对", "evidence_ids": ["not-mine"]},
    )
    assert bad.status_code == 422

    bad_status = await client.post(
        f"{plan_url}/progress",
        params={"user_id": user_id},
        json={"skill": "RAG", "stage": 2, "status": "已完成"},
    )
    assert bad_status.status_code == 422

    updated = await client.post(f"{plan_url}/progress", params={"user_id": user_id}, json={
        "skill": "RAG", "stage": 1, "status": "已核对", "expected_revision": 1,
    })
    assert updated.is_success and updated.json()["revision"] == 2
    stale = await client.post(f"{plan_url}/progress", params={"user_id": user_id}, json={
        "skill": "RAG", "stage": 1, "actual_hours": 0, "expected_revision": 1,
    })
    assert stale.status_code == 409
    assert (await client.get("/api/v1/learning/plans/manual-plan",
                             params={"user_id": user_id})).status_code == 404
    plan = await client.get(plan_url, params={"user_id": user_id})
    assert plan.status_code == 200
    assert plan.json()["items"][0]["evidence_ids"] == [e_real]
    assert plan.json()["items"][0]["actual_hours"] == 3


async def test_new_tables_are_exported_and_deleted(session_factory):
    user_id = "hy4-privacy"
    async with session_factory() as session:
        session.add_all([
            SavedJob(
                id="sj1", user_id=user_id, title="JD",
                jd_text="要求 Python", source_hash="h1",
            ),
            LearningProgress(id="lp1", user_id=user_id, plan_id="p1", skill="Python", stage=1),
        ])
        await session.commit()
        principal = Principal(
            user_id=user_id, token_id=None,
            scopes=("read", "write", "export", "delete", "manage"),
        )
        exported = await export_user_data(session, principal=principal)
        assert exported["schema_version"] == "1.0"
        assert exported["saved_jobs"][0]["title"] == "JD"
        assert exported["learning_progress"][0]["skill"] == "Python"

        deleted = await delete_user_account(session, principal=principal)
        assert deleted["deleted_counts"]["saved_jobs"] == 1
        assert deleted["deleted_counts"]["learning_progress"] == 1
        assert await session.get(SavedJob, "sj1") is None
        assert await session.get(LearningProgress, "lp1") is None
