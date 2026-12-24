import io
import json
from uuid import uuid4

from docx import Document

from app.api.routes import career_documents as routes
from app.llm.provider import ModelUnavailable
from app.schemas.career_documents import DocumentInput, DocumentWrite, DossierWrite
from app.security import Principal
from app.services.career_documents import (
    draft_document,
    forget_document,
    save_document,
    write_dossier,
)


async def test_dossier_resume_and_intro_versions_share_owned_confirmed_input(client):
    user_id = "document-owner"
    root = f"/api/v1/career/{user_id}"
    imported = await client.post("/api/v1/evidence/text", json={
        "user_id": user_id, "content": "使用 Python 开发数据核对工具。",
    })
    assert imported.is_success, imported.text
    source_id = imported.json()["items"][0]["id"]
    draft_entry = await client.get(f"{root}/dossier/source-draft/{source_id}")
    assert draft_entry.is_success, draft_entry.text
    repeated_draft = await client.get(f"{root}/dossier/source-draft/{source_id}")
    assert repeated_draft.json() == draft_entry.json()
    assert (await client.get(f"{root}/dossier")).json()["revision"] == 0
    project = {
        **draft_entry.json(), "title": "数据核对工具", "organization": "教学实践",
        "skills": ["Python"], "bullets": ["实现每周的数据核对。"],
    }
    payload = {
        "expected_revision": 0, "basic_info": {"name": "林澈", "headline": "数据分析"},
        "entries": [project], "section_states": {"award": "none"},
    }
    saved = await client.put(f"{root}/dossier", json=payload)
    assert saved.is_success, saved.text
    assert saved.json()["section_states"] == {"project": "provided", "award": "none"}
    assert (await client.put(f"{root}/dossier", json=payload)).status_code == 409

    intro = await client.post(f"{root}/documents/draft", json={
        "kind": "interview_intro", "purpose": "数据质量岗位", "language": "zh-CN",
    })
    assert intro.is_success, intro.text
    assert intro.json()["generation_method"] == "deterministic_template"
    assert "数据质量岗位" in str(intro.json()["content"])

    resume = await client.post(f"{root}/documents/draft", json={"kind": "resume"})
    assert resume.is_success, resume.text
    draft = resume.json()
    draft.pop("generation_method")
    draft["content"]["sections"][-1]["lines"].append("可以在 Word 中继续编辑。")
    save_payload = {**draft, "save_key": str(uuid4())}
    v1 = await client.post(f"{root}/documents", json=save_payload)
    assert v1.status_code == 201, v1.text
    repeated = await client.post(f"{root}/documents", json=save_payload)
    assert repeated.json()["id"] == v1.json()["id"]
    conflicting_save = await client.post(f"{root}/documents", json={
        **save_payload, "content": {**draft["content"], "title": "不同的内容"},
    })
    assert conflicting_save.status_code == 409
    version = v1.json()
    endpoint = f"{root}/documents/{version['id']}/download"
    md = await client.get(endpoint)
    word = await client.get(endpoint, params={"format": "docx"})
    assert word.is_success and md.is_success
    name = f'LifeLens-{version["kind"]}-v{version["version"]}'
    assert md.headers["content-disposition"] == f'attachment; filename="{name}.md"'
    assert word.headers["content-disposition"] == f'attachment; filename="{name}.docx"'
    assert "可以在 Word 中继续编辑。" in md.text
    paragraphs = [item.text for item in Document(io.BytesIO(word.content)).paragraphs]
    assert "可以在 Word 中继续编辑。" in paragraphs and "林澈 · 简历" in paragraphs
    assert not any("获奖" in line for line in paragraphs)
    denied = await client.get(f"/api/v1/career/another-user/documents/{version['id']}/download")
    assert denied.status_code == 404

    draft["content"]["sections"][-1]["lines"] = ["新的编辑版本。"]
    next_version = await client.post(f"{root}/documents", json={
        **draft, "document_id": version["document_id"], "expected_version": 1,
        "save_key": str(uuid4()),
    })
    assert next_version.status_code == 201 and next_version.json()["version"] == 2
    stale_version = await client.post(f"{root}/documents", json={
        **draft, "document_id": version["document_id"], "expected_version": 1,
        "save_key": str(uuid4()),
    })
    assert stale_version.status_code == 409
    assert "可以在 Word 中继续编辑。" in (await client.get(endpoint)).text
    assert (await client.delete(f"/api/v1/evidence/{source_id}")).is_success
    assert (await client.get(f"{root}/documents")).json() == []
    assert (await client.get(endpoint)).status_code == 404
    assert (await client.get(f"{root}/dossier")).json()["entries"][0]["source_refs"] == []


async def test_document_save_rejects_changed_inputs_and_keeps_other_workspace_empty(client):
    user_id = "stale-resume"
    root = f"/api/v1/career/{user_id}"
    saved = await client.put(f"{root}/dossier", json={
        "expected_revision": 0, "basic_info": {"name": "林澈"},
    })
    assert saved.is_success, saved.text
    draft = (await client.post(f"{root}/documents/draft", json={"kind": "resume"})).json()
    draft.pop("generation_method")
    changed = await client.put(f"{root}/dossier", json={
        "expected_revision": 1, "basic_info": {"name": "林澈", "headline": "数据方向"},
    })
    assert changed.is_success, changed.text
    denied = await client.post(f"{root}/documents", json={**draft, "save_key": str(uuid4())})
    assert denied.status_code == 409
    assert (await client.get(f"{root}/documents")).json() == []
    elsewhere = await client.post(
        "/api/v1/career/elsewhere/documents/draft", json={"kind": "resume"},
    )
    assert elsewhere.status_code == 422


async def test_dossier_replacement_updates_evidence_without_reintroducing_old_text(client):
    user_id = "edit-dossier"
    root = f"/api/v1/career/{user_id}"
    project = {
        "id": str(uuid4()), "section": "project", "title": "日志服务",
        "bullets": ["使用 Python 完成日志统计。"],
    }
    assert (await client.put(f"{root}/dossier", json={
        "expected_revision": 0, "entries": [project],
    })).is_success
    profile = await client.post(f"/api/v1/profiles/{user_id}/rebuild")
    assert profile.is_success and profile.json()["freshness"]["status"] == "current"
    project["bullets"] = ["使用 Java 重写日志服务。"]
    revised = await client.put(f"{root}/dossier", json={
        "expected_revision": 1, "entries": [project],
    })
    assert revised.is_success, revised.text
    items = (await client.get("/api/v1/evidence", params={"user_id": user_id})).json()["items"]
    assert len(items) == 1 and "Java" in items[0]["content"] and "Python" not in items[0]["content"]
    stale = (await client.get(f"/api/v1/profiles/{user_id}")).json()["freshness"]
    assert stale["status"] == "stale" and stale["evidence_revision"] == 2


async def test_polish_is_opt_in_and_does_not_modify_facts_or_persist_draft(client, monkeypatch):
    user_id = "document-polish"
    root = f"/api/v1/career/{user_id}"
    row = {
        "id": str(uuid4()), "section": "project", "title": "校验工具",
        "bullets": ["做了 3 类测试", "减少重复输入", "联系 team@example.com"],
    }
    saved = await client.put(f"{root}/dossier", json={
        "expected_revision": 0, "basic_info": {"email": "owner@example.com"}, "entries": [row],
    })
    assert saved.is_success, saved.text

    class Provider:
        diagnostics = {"provider": "compatible"}
        requests = []
        online = True

        async def generate_json(self, **kwargs):
            self.requests.append(json.loads(kwargs["user_prompt"]))
            if not self.online:
                raise ModelUnavailable("timeout")
            return {"rewrites": ["完成了 30 类测试", "减少了重复输入"]}

    model = Provider()
    monkeypatch.setattr(routes, "get_llm_provider", lambda: model)
    url = f"{root}/documents/draft"
    baseline = (await client.post(url, json={"kind": "resume"})).json()
    assert not model.requests
    polished = await client.post(url, json={"kind": "resume", "polish": True})
    assert polished.is_success, polished.text
    assert model.requests == [["做了 3 类测试", "减少重复输入"]]
    assert polished.json()["content"] == baseline["content"]
    assert [row["text"] for row in polished.json()["polish_suggestions"]] == ["减少了重复输入"]
    assert (await client.get(f"{root}/documents")).json() == []
    model.online = False
    failed = (await client.post(url, json={"kind": "resume", "polish": True})).json()
    assert failed["polish_status"] == "model_unavailable"
    assert failed["content"] == baseline["content"]


async def test_docx_source_fields_remain_draft_until_user_saves(client):
    user_id = "dossier-docx"
    root = f"/api/v1/career/{user_id}"
    docx = Document()
    docx.add_paragraph("项目名称：课程管理工具\n角色：测试维护\n起止时间：2025 年")
    buffer = io.BytesIO()
    docx.save(buffer)
    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    response = await client.post("/api/v1/evidence/file", data={"user_id": user_id},
                                 files={"upload": ("sample.docx", buffer.getvalue(), mime)})
    assert response.is_success, response.text
    source = response.json()["items"][0]["id"]
    draft = (await client.get(f"{root}/dossier/source-draft/{source}")).json()
    assert draft["title"] == "课程管理工具"
    assert draft["role"] == "测试维护" and draft["period"] == "2025 年"
    assert (await client.get(f"{root}/dossier")).json()["entries"] == []


async def test_shared_document_service_keeps_manual_draft_available_without_model(session_factory):
    user_id = "direct-document"
    principal = Principal(user_id=user_id, token_id=None, scopes=("*",))
    async with session_factory() as session:
        await write_dossier(session, principal, DossierWrite(
            expected_revision=0, basic_info={"name": "林澈", "headline": "数据分析"},
        ))
        await session.commit()
    async with session_factory() as session:
        draft = await draft_document(
            session, user_id, DocumentInput(kind="personal_bio", polish=True),
        )
        assert draft["polish_status"] == "model_not_configured"
        assert draft["content"]["sections"][0]["lines"] == ["数据分析"]
        payload = DocumentWrite.model_validate({
            key: draft[key] for key in ("input", "content", "dossier_revision", "deletion_epoch")
        } | {"save_key": str(uuid4())})
        version = await save_document(session, user_id, payload)
        await session.commit()
        document_id = version.document_id
        assert version.version == 1
    async with session_factory() as session:
        await forget_document(session, "other-owner", document_id)
        replay = await save_document(session, user_id, payload)
        assert replay.document_id == document_id
        await forget_document(session, user_id, document_id)
        await session.commit()
    async with session_factory() as session:
        replacement = await save_document(session, user_id, payload.model_copy(
            update={"save_key": uuid4()},
        ))
        assert replacement.document_id != document_id


async def test_interview_story_draft_is_read_only_and_tracks_dossier_evidence(client):
    user_id = "star-owner"
    entry_id = str(uuid4())
    dossier_url = f"/api/v1/career/{user_id}/dossier"
    entries = [{
        "id": entry_id, "section": "project", "title": "日志服务",
        "role": "维护数据校验", "bullets": ["用 Python 检查日志输入。"],
    }]
    saved = await client.put(dossier_url, json={"expected_revision": 0, "entries": entries})
    assert saved.is_success, saved.text
    path = f"/api/v1/profiles/{user_id}/interview-stories"
    reply = await client.get(f"{path}/draft/{entry_id}")
    assert reply.is_success, reply.text
    draft = reply.json()
    assert draft["task"] == "维护数据校验" and draft["result"] == ""
    assert len(draft["evidence_ids"]) == 1
    assert (await client.get(path)).json()["stories"] == []
    denied = await client.get(f"/api/v1/profiles/another-user/interview-stories/draft/{entry_id}")
    assert denied.status_code == 404
    draft.pop("notes")
    created = await client.post(path, json={**draft, "action": "我实现了日志输入校验。"})
    assert created.is_success, created.text
    story = (await client.get(path)).json()["stories"][0]
    assert story["action"] == "我实现了日志输入校验。" and story["task"] == draft["task"]
    removed = await client.put(dossier_url, json={"expected_revision": 1, "entries": []})
    assert removed.is_success, removed.text
    assert (await client.get(path)).json()["stories"] == []
    assert (await client.post(path, json=draft)).status_code == 422
