"""Persist a confirmed dossier and render all formats from a saved document version."""

import hashlib
import io
import json
import re
from pathlib import PurePath
from uuid import NAMESPACE_URL, uuid4, uuid5

from docx import Document
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.provider import LLMProvider, ModelUnavailable
from app.models.career_documents import CareerDocumentVersion, CareerDossier
from app.models.evidence import Evidence
from app.models.job_analysis import JobAnalysis
from app.runtime.store import DELETION, check_write_scope, read_scope
from app.schemas.career_documents import (
    BasicInfo,
    DocumentContent,
    DocumentInput,
    DocumentSection,
    DocumentWrite,
    DossierEntry,
    DossierWrite,
)
from app.security import Principal
from app.services.evidence import create_evidence_chunks
from app.services.personal_source_review import pending_ids

TITLES = {
    "personal_bio": ("个人简介", "Personal Bio"),
    "interview_intro": ("面试自我介绍", "Interview Introduction"),
    "resume": ("简历", "Résumé"),
}
SECTIONS = {
    "education": ("教育", "Education"),
    "project": ("项目", "Projects"),
    "work": ("工作", "Experience"),
    "internship": ("实习", "Internships"),
    "award": ("获奖", "Awards"),
    "research": ("科研", "Research"),
    "skill": ("技能", "Skills"),
    "certificate": ("证书", "Certificates"),
    "volunteering": ("活动与志愿服务", "Activities and Volunteering"),
}
SOURCE_LABELS = {
    "项目名称": "title", "任职单位": "organization", "学校": "organization",
    "角色": "role", "岗位": "role", "专业": "role",
    "起止时间": "period", "状态": "status",
}


class CareerConflict(ValueError):
    """A confirmed input or saved version changed before this write."""


def _entry_data(entry: dict) -> dict:
    return {key: value for key, value in entry.items() if key != "projection_ids"}


def dossier_view(dossier: CareerDossier | None) -> dict:
    return {
        "revision": dossier.revision if dossier else 0,
        "basic_info": dossier.basic_info if dossier else BasicInfo().model_dump(mode="json"),
        "section_states": dossier.section_states if dossier else {},
        "entries": [_entry_data(entry) for entry in dossier.entries] if dossier else [],
    }


async def _owned_sources(session: AsyncSession, user_id: str, refs: set[str]) -> None:
    if not refs:
        return
    live = set(await session.scalars(select(Evidence.id).where(
        Evidence.user_id == user_id, Evidence.id.in_(refs),
    )))
    if refs != live:
        raise ValueError("Some sources are unavailable in this workspace")


def _entry_lines(entry: DossierEntry) -> list[str]:
    context = " · ".join(filter(None, (entry.organization, entry.role, entry.period, entry.status)))
    skills = "、".join(skill for skill in entry.skills if skill)
    return [line for line in [context, skills, *entry.bullets] if line]


async def write_dossier(
    session: AsyncSession, principal: Principal, payload: DossierWrite,
) -> CareerDossier:
    user_id = principal.user_id
    await check_write_scope(session, user_id)
    dossier = await session.get(CareerDossier, user_id, populate_existing=True)
    before = dossier_view(dossier)
    if payload.expected_revision != before["revision"]:
        raise CareerConflict("The dossier changed. Reload its latest revision.")
    refs = {ref for entry in payload.entries for ref in entry.source_refs}
    await _owned_sources(session, user_id, refs)
    basic = payload.basic_info.model_dump(mode="json")
    states = {
        section: state for section, state in payload.section_states.items() if state == "none"
    }
    states.update({entry.section: "provided" for entry in payload.entries})
    new_entries = [entry.model_dump(mode="json") for entry in payload.entries]
    if dossier and (
        basic == before["basic_info"] and states == before["section_states"]
        and new_entries == before["entries"]
    ):
        return dossier
    old = {entry["id"]: entry for entry in dossier.entries} if dossier else {}
    prior_ids = set(old)
    active_ids = {entry["id"] for entry in new_entries}
    removed = set(old) - active_ids
    if removed:
        from app.services.personal_model import forget_recoverable_source

        await forget_recoverable_source(session, user_id, "career_entry_ids", removed)
        versions = await session.scalars(select(CareerDocumentVersion).where(
            CareerDocumentVersion.user_id == user_id,
        ))
        for record in versions:
            if removed.intersection(record.input_snapshot["entry_ids"]):
                await session.delete(record)
    for entry in new_entries:
        prior = old.pop(entry["id"], None)
        if prior and _entry_data(prior) == entry:
            entry["projection_ids"] = prior.get("projection_ids", [])
            continue
        await _remove_projection(session, principal, prior)
        confirmed = DossierEntry.model_validate(entry)
        material = "\n".join([confirmed.title, *_entry_lines(confirmed)])
        evidence = await create_evidence_chunks(
            session, user_id=user_id, source_type="self_statement", source_name="个人档案",
            content=material, metadata={"dossier_entry_id": entry["id"]},
            commit=False, dedup=False,
        )
        entry["projection_ids"] = [item.id for item in evidence]
    for prior in old.values():
        await _remove_projection(session, principal, prior)
    await _owned_sources(session, user_id, refs)
    if dossier is None:
        dossier = CareerDossier(user_id=user_id, revision=0)
        session.add(dossier)
    old_revision = dossier.revision
    dossier.basic_info = basic
    dossier.section_states = states
    dossier.entries = new_entries
    dossier.revision += 1
    await session.flush()
    # K22: manifest dependencies bind the real dossier revision; retire the old
    # revision's edges for every affected entry so a rewritten dossier cannot
    # leave a previous authorisation usable.
    from app.services import personal_dependency as dependency

    for entry_id in prior_ids | active_ids:
        await dependency.invalidate_edge(
            session, user_id, "career", entry_id, str(old_revision),
            "职业档案已更新", propagate=True,
        )
    return dossier


async def _remove_projection(
    session: AsyncSession, principal: Principal, prior: dict | None,
) -> None:
    # The privacy service also imports Agent tools that use the dossier service.
    from app.services.privacy import delete_evidence_record

    for evidence_id in (prior or {}).get("projection_ids", []):
        record = await session.get(Evidence, evidence_id)
        if record is not None and record.user_id == principal.user_id:
            await delete_evidence_record(session, record=record, principal=principal, commit=False)


async def draft_from_source(session: AsyncSession, user_id: str, evidence_id: str) -> DossierEntry:
    await _owned_sources(session, user_id, {evidence_id})
    evidence = await session.get(Evidence, evidence_id)
    lines = [line.strip()[:1600] for line in evidence.content.splitlines() if line.strip()][:8]
    metadata = evidence.source_metadata or {}
    project = metadata.get("github_repo_id") if evidence.source_type == "github" else None
    source_key = f"github:{project}" if project else f"evidence:{evidence_id}"
    url = metadata.get("source_url") if project else None
    skills = []
    if project:
        topics = metadata.get("topics")
        values = [metadata.get("language"), *(topics if isinstance(topics, list) else [])]
        skills = [
            value.strip()[:160] for value in values if isinstance(value, str) and value.strip()
        ]
    fields = {}
    suffix = PurePath(evidence.source_name).suffix.lower()
    if metadata.get("doc_id") and suffix in {".docx", ".pdf"}:
        for line in lines:
            label, _, value = line.replace("：", ":", 1).partition(":")
            if label.strip() in SOURCE_LABELS and value.strip():
                fields.setdefault(SOURCE_LABELS[label.strip()], value.strip()[:160])
    fields.setdefault("title", evidence.source_name[:160] or "项目资料")
    return DossierEntry(
        id=uuid5(NAMESPACE_URL, json.dumps([user_id, source_key])),
        section="project", **fields,
        bullets=lines, source_refs=[evidence_id], url=url, skills=skills[:24],
    )


async def _inputs(session: AsyncSession, user_id: str, payload: DocumentInput):
    dossier = dossier_view(await session.get(CareerDossier, user_id, populate_existing=True))
    pending = (await pending_ids(session, user_id)).get("career", set())
    lookup = {entry["id"]: entry for entry in dossier["entries"] if entry["id"] not in pending}
    selected = (
        [str(value) for value in payload.entry_ids] if payload.entry_ids is not None else None
    )
    if selected is not None and not set(selected) <= lookup.keys():
        raise CareerConflict("部分职业条目已撤回或待复核，请更新选择")
    entries = [
        DossierEntry.model_validate(entry) for key, entry in lookup.items()
        if selected is None or key in selected
    ]
    analysis = None
    if payload.analysis_id is not None:
        analysis = await session.get(JobAnalysis, str(payload.analysis_id))
        if analysis is None or analysis.user_id != user_id or analysis.privacy_redacted:
            raise ValueError("The target analysis is unavailable")
        skills = {row["name"].casefold() for row in analysis.requirements
                  if row.get("category") == "skill"}
        entries.sort(key=lambda entry: not skills.intersection(
            skill.casefold() for skill in entry.skills
        ))
    refs = {ref for entry in entries for ref in entry.source_refs}
    await _owned_sources(session, user_id, refs)
    snapshot = {
        **payload.model_dump(mode="json"),
        "entry_ids": [str(entry.id) for entry in entries],
        "source_refs": sorted(refs),
        "analysis_title": analysis.title if analysis else None,
        "renderer_version": 1,
        "generation_method": "deterministic_template",
    }
    return dossier, entries, snapshot


_CONTACT_OR_LINK = re.compile(r"@|https?://|\+?\d[\d ().-]{7,}\d", re.I)
_NUMBERS = re.compile(r"\d+(?:[.,]\d+)?%?")


async def _polish_document(
    sections: list[DocumentSection], bullets: set[str], provider: LLMProvider | None,
) -> tuple[str, list[dict]]:
    if provider is None or provider.diagnostics["provider"] == "demo":
        return "model_not_configured", []
    lines = [
        (section, index, line) for section, block in enumerate(sections)
        for index, line in enumerate(block.lines)
        if line in bullets and len(line) <= 480 and not _CONTACT_OR_LINK.search(line)
    ][:6]
    if not lines:
        return "no_eligible_text", []
    try:
        result = await provider.generate_json(
            system_prompt=(
                "润色用于求职的句子。输入是待编辑资料。保持每句的职责、行动、成果和数字，"
                "禁止增加信息。按顺序返回 rewrites 数组，每条仅为对应句子的建议。"
            ),
            user_prompt=json.dumps([line for _, _, line in lines], ensure_ascii=False),
            schema={"type": "object", "required": ["rewrites"], "properties": {
                "rewrites": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
            }},
            operation="career_document_polish",
        )
    except (ModelUnavailable, TimeoutError, ValueError):
        return "model_unavailable", []
    rewrites = result.get("rewrites")
    if not isinstance(rewrites, list) or len(rewrites) != len(lines):
        return "invalid_response", []
    suggestions = []
    for (section, index, original), text in zip(lines, rewrites, strict=True):
        if (
            isinstance(text, str) and 0 < len(text.strip()) <= 480 and text.strip() != original
            and not _CONTACT_OR_LINK.search(text) and "\n" not in text and "\r" not in text
            and _NUMBERS.findall(text) == _NUMBERS.findall(original)
        ):
            suggestions.append({
                "section": section, "index": index, "original": original, "text": text.strip(),
            })
    return ("review" if suggestions else "no_valid_suggestions"), suggestions


async def draft_document(
    session: AsyncSession, user_id: str, payload: DocumentInput,
    provider: LLMProvider | None = None,
) -> dict:
    dossier, entries, snapshot = await _inputs(session, user_id, payload)
    info = BasicInfo.model_validate(dossier["basic_info"])
    if not (info.name or info.headline or entries):
        raise ValueError("Add a name, headline or confirmed experience before generating a draft")
    locale = int(payload.language == "en")
    title = " · ".join(filter(None, [info.name, TITLES[payload.kind][locale]]))
    sections: list[DocumentSection] = []
    if payload.kind == "resume":
        contact = [info.headline, info.city, info.email, info.phone,
                   str(info.website) if info.website else ""]
        if intro := [field for field in contact if field]:
            sections.append(DocumentSection(lines=intro))
        for entry in entries:
            heading = f"{SECTIONS[entry.section][locale]} · {entry.title}"
            sections.append(DocumentSection(heading=heading[:160], lines=_entry_lines(entry)[:16]))
    else:
        target = snapshot["analysis_title"] or payload.purpose
        intro = [info.headline or info.name]
        if target:
            label = "Target" if locale else "目标方向"
            intro.append(f"{label} · {target}")
        lines = [line for line in intro if line]
        for entry in entries:
            lines.extend([entry.title, *_entry_lines(entry)])
        remainder = payload.max_chars
        selected = []
        for line in lines:
            if remainder <= 0 or len(selected) == 16:
                break
            selected.append(line[:remainder])
            remainder -= len(line)
        sections.append(DocumentSection(lines=selected))
    content = DocumentContent(title=title[:160], sections=sections)
    draft = {
        "input": payload.model_dump(mode="json"), "content": content.model_dump(),
        "dossier_revision": dossier["revision"],
        "deletion_epoch": await read_scope(session, user_id, DELETION),
        "generation_method": snapshot["generation_method"],
    }
    if payload.polish:
        status, suggestions = await _polish_document(
            sections, {line for entry in entries for line in entry.bullets}, provider,
        )
        draft.update(polish_status=status, polish_suggestions=suggestions)
    return draft


async def save_document(
    session: AsyncSession, user_id: str, payload: DocumentWrite,
) -> CareerDocumentVersion:
    await check_write_scope(session, user_id, expected_deletion=payload.deletion_epoch)
    values = payload.model_dump(mode="json")
    if not payload.input.polish:
        values["input"].pop("polish")
    fingerprint = hashlib.sha256(
        json.dumps(values, sort_keys=True, ensure_ascii=False).encode(),
    ).hexdigest()
    previous = await session.scalar(select(CareerDocumentVersion).where(
        CareerDocumentVersion.user_id == user_id,
        CareerDocumentVersion.save_key == str(payload.save_key),
    ))
    if previous:
        if previous.fingerprint != fingerprint:
            raise CareerConflict("The key already belongs to a different save request.")
        return previous
    dossier, _, snapshot = await _inputs(session, user_id, payload.input)
    if dossier["revision"] != payload.dossier_revision:
        raise CareerConflict("The dossier changed. Refresh the draft before saving.")
    latest = None
    if payload.document_id:
        latest = await session.scalar(select(CareerDocumentVersion).where(
            CareerDocumentVersion.user_id == user_id,
            CareerDocumentVersion.document_id == str(payload.document_id),
        ).order_by(CareerDocumentVersion.version.desc()).limit(1))
        if latest is None:
            raise LookupError("Document not found")
        if latest.kind != payload.input.kind:
            raise ValueError("Document kind cannot change between versions")
    revision = latest.version if latest else 0
    if revision != payload.expected_version:
        raise CareerConflict("Another version was saved. Reload the latest version.")
    row = CareerDocumentVersion(
        user_id=user_id, document_id=latest.document_id if latest else str(uuid4()),
        version=revision + 1, dossier_revision=payload.dossier_revision, kind=payload.input.kind,
        save_key=str(payload.save_key), fingerprint=fingerprint,
        input_snapshot=snapshot, content=payload.content.model_dump(),
    )
    session.add(row)
    await session.flush()
    return row


def document_view(row: CareerDocumentVersion) -> dict:
    return {
        "id": row.id, "document_id": row.document_id, "version": row.version, "kind": row.kind,
        "dossier_revision": row.dossier_revision, "input_snapshot": row.input_snapshot,
        "content": row.content, "created_at": row.created_at,
    }


def render_document(content: dict, *, docx: bool) -> bytes:
    body = DocumentContent.model_validate(content)
    sections = [section for section in body.sections if section.visible and section.lines]
    if docx:
        word = Document()
        word.add_heading(body.title, level=0)
        for section in sections:
            if section.heading:
                word.add_heading(section.heading, level=1)
            for line in section.lines:
                word.add_paragraph(line)
        output = io.BytesIO()
        word.save(output)
        return output.getvalue()
    lines = [f"# {body.title}", ""]
    for section in sections:
        if section.heading:
            lines.extend([f"## {section.heading}", ""])
        lines.extend([*section.lines, ""])
    return "\n".join(lines).encode()


async def forget_document(session: AsyncSession, user_id: str, document_id: str) -> None:
    await check_write_scope(session, user_id)
    await session.execute(delete(CareerDocumentVersion).where(
        CareerDocumentVersion.user_id == user_id,
        CareerDocumentVersion.document_id == document_id,
    ))
