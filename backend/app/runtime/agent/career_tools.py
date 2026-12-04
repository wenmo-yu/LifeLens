"""Career domain reads and drafts for the Agent gateway."""

import hashlib
import json
from datetime import date
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import String, select

from app.llm.provider import DemoProvider
from app.models.agent import AgentApproval, AgentArtifact, AgentToolResult
from app.models.career_documents import CareerDocumentVersion, CareerDossier
from app.models.career_report import CareerReport
from app.models.evidence import Evidence
from app.models.job_analysis import JobAnalysis
from app.models.learning import LearningProgress, SavedJob
from app.models.profile_update import ProfileUpdateProposal
from app.runtime.agent.context import MAX_TOOL_RESULT_BYTES, result_size
from app.runtime.store import DELETION, read_scope
from app.schemas.career_documents import DocumentInput, DocumentWrite
from app.schemas.job import JobAnalysisInput, JobSelfAssessment
from app.schemas.personal_planning import CareerActivation, PlanRevisions
from app.services import personal_planning
from app.services.career_documents import dossier_view, draft_document, save_document
from app.services.job_requirements import extract_requirements_with_fallback
from app.services.jobs import (
    job_analysis_is_current,
    job_comparison_fields,
    job_decision_fields,
    job_inputs,
    persist_analysis,
    prepare_job_analysis,
)
from app.services.learning_progress import (
    ProgressCreate,
    owned_plan,
    progress_item,
    read_progress,
    save_progress,
)
from app.services.personal_source_review import pending_ids, pending_projection_ids
from app.services.profile_state import read_build_status
from app.services.profile_updates import draft_changes_with_diagnostics
from app.services.reports import draft_report, persist_report, report_inputs
from app.wiki.search import search_wiki_pages

DOMAIN_RULES = DemoProvider()


def text_arg(args: dict, key: str, maximum: int) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
        raise ValueError(f"{key} must contain 1–{maximum} characters")
    return value.strip()


async def get_evidence(session, user_id, args, _context):
    evidence_id = text_arg(args, "evidence_id", 36)
    if evidence_id in await pending_projection_ids(session, user_id):
        raise ValueError("该证据的来源待复核")
    item = await session.scalar(select(Evidence).where(
        Evidence.id == evidence_id, Evidence.user_id == user_id,
    ))
    if item is None:
        raise ValueError("Evidence not found")
    sources = (item.source_metadata or {}).get("sources", [])
    return {"items": [{
        "evidence_id": item.id, "source_name": item.source_name, "source_type": item.source_type,
        "content": item.content[:3000], "sources": sources[:8],
    }]}


async def search_wiki(session, user_id, args, _context):
    pages = await search_wiki_pages(
        session, user_id=user_id, query=text_arg(args, "query", 2000), limit=5,
    )
    return {"pages": pages}


async def get_job_requirements(_session, _user_id, args, context):
    requirements, extraction = await extract_requirements_with_fallback(
        text_arg(args, "jd_text", 40_000), provider=context.provider or DOMAIN_RULES,
    )
    return {"requirements": requirements, "extraction": extraction}


async def _analysis(session, user_id, analysis_id, profile, valid_ids):
    row = await session.scalar(select(JobAnalysis).where(
        JobAnalysis.id == analysis_id, JobAnalysis.user_id == user_id,
    ))
    if row is None or row.privacy_redacted:
        raise ValueError("Job analysis not found")
    freshness = await read_build_status(session, user_id)
    if not job_analysis_is_current(row, profile, valid_ids, freshness):
        raise ValueError("Job analysis is out of date. Analyze the JD again.")
    return row


def has_self_assessment(report: dict) -> bool:
    facts = report.get("self_assessment") or {}
    return bool(facts.get("education") or facts.get("confirmed_gaps"))


def _analysis_result(row):
    return {
        **job_comparison_fields(row), "title": row.title, "score": row.score,
        "matches": row.matches, "gaps": row.gaps, "summary": row.report["summary"],
        "verify": row.report.get("verification_items", []),
        "extraction": row.report.get("requirement_extraction", {}),
    }


async def get_job_analysis(session, user_id, args, _context):
    analysis_id = text_arg(args, "analysis_id", 36)
    profile, valid_ids = await job_inputs(session, user_id, require_profile=False)
    return _analysis_result(await _analysis(session, user_id, analysis_id, profile, valid_ids))


async def compare_jobs(session, user_id, args, _context):
    ids = args.get("analysis_ids")
    if not isinstance(ids, list) or not 2 <= len(ids) <= 3:
        raise ValueError("analysis_ids must contain 2–3 saved analyses")
    ids = [text_arg({"id": item}, "id", 36) for item in ids]
    if len(set(ids)) != len(ids):
        raise ValueError("Provide distinct analysis IDs")
    profile, valid_ids = await job_inputs(session, user_id, require_profile=False)
    return {"jobs": [_analysis_result(
        await _analysis(session, user_id, item, profile, valid_ids),
    ) for item in ids]}


async def _job_draft(session, user_id, args, context):
    job = JobAnalysisInput.model_validate({
        key: val for key, val in args.items() if key in _JD
    })
    requirements, extraction = await extract_requirements_with_fallback(
        job.jd_text, provider=context.provider or DOMAIN_RULES,
    )
    return await prepare_job_analysis(
        session, user_id, **job.model_dump(), requirements=requirements, extraction=extraction,
    )


async def analyze_skill_gap(session, user_id, args, context):
    result = await _job_draft(session, user_id, args, context)
    proposed = has_self_assessment(result["report"])
    def visible(rows):
        return [
            {**row, "assessment_source": "proposed"}
            if proposed and row.get("assessment_source") == "user_confirmed" else row
            for row in rows
        ]
    return {
        "draft": True, "title": result["title"], "_analysis": result,
        **job_decision_fields(result["report"]),
        "self_assessment_status": "proposed" if proposed else "empty",
        "score": result["score"], "gaps": visible(result["gaps"]),
        "matches": visible(result["matches"]),
        "verify": result["report"]["verification_items"],
        "coverage": result["report"]["match_coverage"],
        "extraction": result["report"]["requirement_extraction"],
    }


async def get_learning_plan(session, user_id, args, _context):
    analysis_id = text_arg(args, "analysis_id", 36)
    row = await owned_plan(session, user_id, analysis_id)
    return {"analysis_id": row.id, "learning_path": row.learning_path}


async def propose_learning_plan(session, user_id, args, context):
    result = await _job_draft(session, user_id, args, context)
    return {
        "draft": True, "title": result["title"], "learning_path": result["learning_path"],
        **job_decision_fields(result["report"]),
        "self_assessment_status": "proposed" if has_self_assessment(result["report"]) else "empty",
        "_analysis": result,
        "extraction": result["report"]["requirement_extraction"],
    }


async def get_learning_progress(session, user_id, args, _context):
    plan_id = text_arg(args, "plan_id", 128)
    return await read_progress(session, user_id, plan_id)


def _report_input_digest(inputs) -> str:
    canonical = json.dumps(inputs, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


async def generate_career_report(session, user_id, args, context):
    analysis_id = text_arg(args, "analysis_id", 36)
    inputs = await report_inputs(session, user_id=user_id, job_analysis_id=analysis_id)
    content, title, diagnostics = await draft_report(
        session, user_id=user_id, job_analysis_id=analysis_id, inputs=inputs,
        provider=context.provider or DOMAIN_RULES,
    )
    return {
        "draft": True, "analysis_id": analysis_id, "title": title, "report": content,
        "diagnostics": diagnostics, "_inputs_digest": _report_input_digest(inputs),
    }


async def propose_profile_update(session, user_id, args, context):
    message = text_arg(args, "message", 2000)
    snapshot = await read_build_status(session, user_id)
    changes, diagnostics = await draft_changes_with_diagnostics(
        message, provider=context.provider or DOMAIN_RULES,
    )
    return {
        "draft": True, "changes": changes, "diagnostics": diagnostics, "_message": message,
        "_profile_snapshot": snapshot,
    }


async def get_career_report(session, user_id, args, _context):
    report_id = text_arg(args, "report_id", 36)
    report = await session.scalar(select(CareerReport).where(
        CareerReport.user_id == user_id, CareerReport.id == report_id,
        CareerReport.privacy_redacted.is_(False),
    ))
    if report is None:
        raise ValueError("Career report not found")
    return {"report_id": report.id, "title": report.title, "version": report.version,
            "stale": report.is_stale, "report": report.content}


async def get_career_dossier(session, user_id, args, _context):
    source = dossier_view(await session.get(CareerDossier, user_id))
    offset = args.get("offset", 0)
    pending = (await pending_ids(session, user_id)).get("career", set())
    entries = [item for item in source["entries"] if item["id"] not in pending]
    end = offset + 5
    return {
        "revision": source["revision"],
        "items": [
            {key: row[key] for key in ("id", "section", "title", "role", "skills", "source_refs")}
            for row in entries[offset:end]
        ],
        "next_offset": end if end < len(entries) else None,
    }


async def list_career_documents(session, user_id, args, _context):
    offset = args.get("offset", 0)
    rows = list(await session.scalars(select(CareerDocumentVersion).where(
        CareerDocumentVersion.user_id == user_id,
    ).order_by(CareerDocumentVersion.created_at.desc(), CareerDocumentVersion.id.desc())
        .offset(offset).limit(6)))
    return {
        "items": [
            {"document_version_id": row.id, "document_id": row.document_id,
             "title": row.content["title"], "kind": row.kind, "version": row.version}
            for row in rows[:5]
        ],
        "next_offset": offset + 5 if len(rows) > 5 else None,
    }


async def generate_career_document(session, user_id, args, _context):
    draft = await draft_document(session, user_id, DocumentInput.model_validate(args))
    return {
        "draft": True, "kind": draft["input"]["kind"], "title": draft["content"]["title"],
        "sections": len(draft["content"]["sections"]), "_document": draft,
    }


async def save_career_document(session, user_id, args, context):
    stored = await get_tool_result(
        session, user_id, context.session_id, args.get("result_id"), allowed=context.result_allowed,
    )
    if stored.tool != "generate_career_document" or "_document" not in stored.data:
        raise ValueError("Use the result reference of an approved career document draft")
    draft = stored.data["_document"]
    payload = DocumentWrite(
        input=draft["input"], content=draft["content"], dossier_revision=draft["dossier_revision"],
        deletion_epoch=draft["deletion_epoch"],
        save_key=uuid5(NAMESPACE_URL, f"{user_id}:{context.session_id}:{stored.id}"),
    )
    row = await save_document(session, user_id, payload)
    return {"document_version_id": row.id, "document_id": row.document_id,
            "title": row.content["title"], "version": row.version}


async def save_job_analysis(session, user_id, args, context):
    draft = await get_tool_result(
        session, user_id, context.session_id, args.get("result_id"), allowed=context.result_allowed,
    )
    if draft.tool not in DRAFT_SOURCES["save_job_analysis"] or "_analysis" not in draft.data:
        raise ValueError("Use the result reference of an analysis or learning plan draft")
    values = draft.data["_analysis"]
    if has_self_assessment(values["report"]):
        approval = (
            await session.get(AgentApproval, context.approval_id) if context.approval_id else None
        )
        if (
            approval is None or not approval.self_assessment_confirmed
            or approval.user_id != user_id or approval.args_digest != context.args_digest
        ):
            raise ValueError("Confirm the displayed self-assessment before saving this analysis.")
    profile, evidence_ids = await job_inputs(session, user_id, require_profile=False)
    freshness = await read_build_status(session, user_id)
    if not job_analysis_is_current(JobAnalysis(**values), profile, evidence_ids, freshness):
        raise ValueError("The profile evidence changed. Generate a new analysis draft.")
    row = await persist_analysis(session, user_id, values)
    return {"analysis_id": row.id, "plan_id": row.id, "title": row.title}


async def save_profile_proposal(session, user_id, args, context):
    draft = await get_tool_result(
        session, user_id, context.session_id, args.get("result_id"), allowed=context.result_allowed,
    )
    if (draft.tool != "propose_profile_update" or not draft.data.get("changes")
            or "_message" not in draft.data):
        raise ValueError("Use the result reference of a non-empty profile proposal")
    snapshot = await read_build_status(session, user_id)
    if draft.data.get("_profile_snapshot") != snapshot:
        raise ValueError("The profile changed. Generate a new proposal draft.")
    row = ProfileUpdateProposal(
        user_id=user_id, message=draft.data["_message"], changes=draft.data["changes"],
        input_snapshot=snapshot,
    )
    session.add(row)
    await session.flush()
    return {"proposal_id": row.id, "status": "pending"}


async def update_learning_progress(session, user_id, args, _context):
    plan_id = text_arg(args, "plan_id", 36)
    progress = ProgressCreate.model_validate(
        {key: val for key, val in args.items() if key != "plan_id"},
    )
    if progress.expected_revision is None:
        raise ValueError("Read the current stage revision first, or use 0 for a new stage.")
    row = await save_progress(session, user_id, plan_id, progress)
    return {"plan_id": plan_id, **progress_item(row)}


async def activate_career_learning(session, user_id, args, context):
    """Agent entry for the same activation service used by the career page."""

    learning_id = text_arg(args, "learning_id", 36)
    goal_id = text_arg(args, "goal_id", 36)
    title = text_arg(args, "title", 500)
    minutes = args.get("planned_minutes")
    if type(minutes) is not int or not 1 <= minutes <= 10_080:
        raise ValueError("planned_minutes must be between 1 and 10080")
    week = date.fromisoformat(text_arg(args, "week_start", 10))
    revisions = PlanRevisions.model_validate(args.get("revisions"))
    request_key = uuid5(
        NAMESPACE_URL, f"lifelens:agent-activation:{user_id}:{context.invocation_id}",
    )
    command = CareerActivation(
        request_key=request_key,
        learning_id=learning_id,
        goal_id=goal_id,
        title=title,
        planned_minutes=minutes,
        week_start=week,
        revisions=revisions,
    )
    try:
        result = await personal_planning.activate_career_learning(session, user_id, command)
    except (personal_planning.PlanConflict, LookupError) as exc:
        raise ValueError(str(exc)) from exc
    return {
        "plan_id": result.id,
        "learning_id": learning_id,
        "week_start": result.week_start.isoformat(),
        "reserved_minutes": result.reserved_minutes,
        "available_minutes": result.available_minutes,
        "ledger_revision": result.ledger_revision,
    }


async def _list_page(session, statement, args, column, *, offset_key="offset", size=5):
    offset = args.get(offset_key, 0)
    if type(offset) is not int or not 0 <= offset <= 1_000_000_000:
        raise ValueError(f"{offset_key} must be a non-negative integer below 1000000001")
    if "query" in args:
        statement = statement.where(column.icontains(text_arg(args, "query", 100), autoescape=True))
    rows = list(await session.scalars(statement.offset(offset).limit(size + 1)))
    return rows[:size], offset + size if len(rows) > size else None


async def list_saved_jobs(session, user_id, args, _context):
    query = select(SavedJob).where(
        SavedJob.user_id == user_id,
    ).order_by(SavedJob.created_at.desc(), SavedJob.id)
    rows, cursor = await _list_page(session, query, args, SavedJob.title)
    return {"jobs": [{"saved_job_id": row.id, "title": row.title} for row in rows],
            "next_offset": cursor}


async def get_saved_job(session, user_id, args, _context):
    row = await session.scalar(select(SavedJob).where(
        SavedJob.user_id == user_id, SavedJob.id == text_arg(args, "saved_job_id", 36),
    ))
    if row is None:
        raise ValueError("Saved job not found")
    return {"saved_job_id": row.id, "title": row.title, "jd_text": row.jd_text}


def _analyses(user_id):
    return select(JobAnalysis).where(
        JobAnalysis.user_id == user_id,
        JobAnalysis.report["privacy_redacted"].as_boolean().is_not(True),
    ).order_by(JobAnalysis.created_at.desc(), JobAnalysis.id)


async def list_job_analyses(session, user_id, args, _context):
    rows, cursor = await _list_page(session, _analyses(user_id), args, JobAnalysis.title)
    return {"jobs": [
        {"analysis_id": row.id, "title": row.title, "score": row.score}
        for row in rows
    ], "next_offset": cursor}


async def list_learning_plans(session, user_id, args, _context):
    # The JSON column stores arrays. Equality works on SQLite and PostgreSQL
    # JSON after mapping to its text representation.
    query = _analyses(user_id).where(JobAnalysis.learning_path.cast(String) != "[]")
    analyses, cursor = await _list_page(session, query, args, JobAnalysis.title, size=3)
    progress = select(LearningProgress.plan_id).where(
        LearningProgress.user_id == user_id,
    ).distinct().order_by(LearningProgress.plan_id)
    plan_ids, progress_cursor = await _list_page(
        session, progress, args, LearningProgress.plan_id, offset_key="progress_offset", size=3,
    )
    return {
        "plans": [
            {"analysis_id": row.id, "title": row.title, "stages": len(row.learning_path)}
            for row in analyses if row.learning_path
        ],
        "progress_plan_ids": plan_ids, "next_offset": cursor,
        "next_progress_offset": progress_cursor,
    }


async def list_artifacts(session, user_id, args, context):
    note_query = select(AgentArtifact).where(
        AgentArtifact.user_id == user_id, AgentArtifact.session_id == context.session_id,
    ).order_by(AgentArtifact.created_at.desc(), AgentArtifact.id)
    report_query = select(CareerReport).where(
        CareerReport.user_id == user_id, CareerReport.privacy_redacted.is_(False),
    ).order_by(CareerReport.version.desc())
    notes, notes_cursor = await _list_page(session, note_query, args, AgentArtifact.title, size=2)
    reports, reports_cursor = await _list_page(
        session, report_query, args, CareerReport.title, offset_key="report_offset", size=2,
    )
    return {
        "notes": [{"artifact_id": row.id, "title": row.title} for row in notes],
        "reports": [
            {"report_id": row.id, "title": row.title, "version": row.version}
            for row in reports
        ],
        "next_offset": notes_cursor, "next_report_offset": reports_cursor,
    }


async def get_tool_result(session, user_id: str, session_id: str, result_id: str, *, allowed=None):
    if not isinstance(result_id, str) or not 1 <= len(result_id) <= 36:
        raise ValueError("Invalid tool result ID")
    epoch = await read_scope(session, user_id, DELETION)
    row = await session.scalar(select(AgentToolResult).where(
        AgentToolResult.id == result_id, AgentToolResult.user_id == user_id,
        AgentToolResult.session_id == session_id, AgentToolResult.input_epoch == epoch,
    ))
    if row is None or (allowed is not None and not await allowed(row.tool)):
        raise ValueError("Tool result not found")
    return row


def _section(data, section: str):
    node = data
    keys = (
        [key.replace("~1", "/").replace("~0", "~") for key in section[1:].split("/")]
        if section.startswith("/") else section.split(".")
    )
    for key in keys:
        if isinstance(node, dict) and key in node and not key.startswith("_"):
            node = node[key]
        elif isinstance(node, list) and key.isascii() and key.isdecimal() and int(key) < len(node):
            node = node[int(key)]
        else:
            raise ValueError("Tool result section not found")
    pointer = "".join("/" + key.replace("~", "~0").replace("/", "~1") for key in keys)
    return node, pointer


async def read_tool_result(session, user_id, args, context):
    row = await get_tool_result(
        session, user_id, context.session_id, args.get("result_id"), allowed=context.result_allowed,
    )
    section = args.get("section")
    offset = args.get("offset", 0)
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a non-negative integer")
    node, pointer = (
        (row.data, "") if section is None else _section(row.data, text_arg(args, "section", 2048))
    )
    values = [key for key in node if not key.startswith("_")] if isinstance(node, dict) else node
    key = "sections" if isinstance(node, dict) else "items"
    if not isinstance(values, (str, list)):
        return {"result_id": row.id, "section": section, "value": values}
    total = len(values)

    def page(end, **extra):
        return {
            "result_id": row.id, "section": section, key: values[offset:end],
            "offset": offset, "total": total, "has_more": end < total,
            "next_offset": end if end < total else None, **extra,
        }

    end = min(total, offset + (2200 if isinstance(values, str) else 5))
    while end > offset:
        result = page(end)
        if result_size(result) <= MAX_TOOL_RESULT_BYTES:
            return result
        if isinstance(values, str):
            end = offset + (end - offset) // 2
        else:
            end -= 1
    if offset < total:
        if isinstance(node, list):
            # Preserve the parent's cursor and allow the reader to open the
            # oversized entry separately without silently skipping its data.
            return {**page(offset + 1), key: [], "open_section": f"{pointer}/{offset}"}
        raise ValueError("Tool result section metadata exceeds the page budget")
    return page(total)


async def save_report_draft(session, user_id, args, context):
    stored = await get_tool_result(
        session, user_id, context.session_id, args.get("result_id"), allowed=context.result_allowed,
    )
    if stored.tool != "generate_career_report":
        raise ValueError("This result is not a career report draft")
    draft = stored.data
    inputs = await report_inputs(session, user_id=user_id, job_analysis_id=draft["analysis_id"])
    if "_inputs_digest" in draft:
        current = _report_input_digest(inputs) == draft["_inputs_digest"]
        diagnostics = draft["diagnostics"]
    else:
        content, title, diagnostics = await draft_report(
            session, user_id=user_id, job_analysis_id=draft["analysis_id"], inputs=inputs,
            provider=DOMAIN_RULES,
        )
        current = title == draft["title"] and content == draft["report"]
    if not current:
        raise ValueError("The report inputs changed. Generate a new draft.")
    report = await persist_report(
        session, user_id=user_id, job_analysis_id=draft["analysis_id"],
        title=draft["title"], content=draft["report"], diagnostics=diagnostics,
    )
    return {"report_id": report.id, "title": report.title, "version": report.version}


_ID = {"type": "string", "minLength": 1, "maxLength": 36}
_OFFSET = {"type": "integer", "minimum": 0, "maximum": 1_000_000_000}
_DISCOVER = {"query": {"type": "string", "minLength": 1, "maxLength": 100}, "offset": _OFFSET}
_REVISIONS = {
    "type": "object",
    "properties": {
        "capacity_revision": {"type": "integer", "minimum": 0},
        "ledger_revision": {"type": "integer", "minimum": 0},
        "goal_revisions": {
            "type": "object",
            "additionalProperties": {"type": "integer", "minimum": 1},
        },
    },
    "required": ["capacity_revision", "ledger_revision", "goal_revisions"],
    "additionalProperties": False,
}
_JD = {
    key: value for key, value in JobAnalysisInput.model_json_schema()["properties"].items()
    if key != "self_assessment"
}
_JD["self_assessment"] = JobSelfAssessment.model_json_schema()
SPECS = (
    (get_career_dossier, "List confirmed dossier entries without contact details.",
     {"offset": _OFFSET}, []),
    (list_career_documents, "List saved résumé and introduction versions.",
     {"offset": _OFFSET}, []),
    (generate_career_document, "Prepare a résumé or introduction for user preview and approval.",
     {key: value for key, value in DocumentInput.model_json_schema()["properties"].items()
      if key != "polish"}, ["kind"]),
    (get_career_report, "Read an existing career report and its version.", {"report_id": _ID},
     ["report_id"]),
    (list_saved_jobs, "Find saved jobs by title. Follow next_offset.", _DISCOVER, []),
    (get_saved_job, "Read a saved job description.", {"saved_job_id": _ID}, ["saved_job_id"]),
    (list_job_analyses, "Find job analyses by title. Follow next_offset.", _DISCOVER, []),
    (list_learning_plans, "Find learning paths and progress plan IDs. Follow next_offset "
     "and next_progress_offset independently.", {**_DISCOVER, "progress_offset": _OFFSET}, []),
    (list_artifacts, "Find reports and session notes by title. Follow next_offset and "
     "next_report_offset independently.", {**_DISCOVER, "report_offset": _OFFSET}, []),
    (read_tool_result, "Read a stored result. Follow next_offset; use open_section for a large "
     "item. Sections use dotted fields or JSON Pointer, including array indices.", {
        "result_id": _ID, "section": {"type": "string", "maxLength": 2048},
        "offset": {"type": "integer", "minimum": 0},
    }, ["result_id"]),
    (get_evidence, "Read one evidence item with source metadata.", {"evidence_id": _ID},
     ["evidence_id"]),
    (search_wiki, "Search the user's compiled Wiki pages.",
     {"query": {"type": "string", "minLength": 1, "maxLength": 2000}}, ["query"]),
    (get_job_requirements, "Extract scorable and qualitative requirements from a JD.",
     {"jd_text": _JD["jd_text"]}, ["jd_text"]),
    (get_job_analysis, "Read a current saved job analysis.", {"analysis_id": _ID}, ["analysis_id"]),
    (compare_jobs, "Compare two or three current saved job analyses.",
     {"analysis_ids": {"type": "array", "items": _ID, "minItems": 2, "maxItems": 3}},
     ["analysis_ids"]),
    (analyze_skill_gap, "Match a JD against the user's evidence-backed profile.", _JD,
     ["title", "jd_text"]),
    (get_learning_plan, "Read the learning path of a saved job analysis.",
     {"analysis_id": _ID}, ["analysis_id"]),
    (propose_learning_plan, "Draft a learning path for a JD without saving it.", _JD,
     ["title", "jd_text"]),
    (get_learning_progress, "Read progress entries for a learning plan.",
     {"plan_id": {"type": "string", "minLength": 1, "maxLength": 128}}, ["plan_id"]),
    (generate_career_report, "Generate an evidence-backed report draft without saving it.",
     {"analysis_id": _ID}, ["analysis_id"]),
    (propose_profile_update, "Suggest profile changes without saving or applying them.",
     {"message": {"type": "string", "minLength": 1, "maxLength": 2000}}, ["message"]),
)

NAMES = frozenset(handler.__name__ for handler, _, _, _ in SPECS)
DRAFT_SOURCES = {
    "save_career_document": frozenset({"generate_career_document"}),
    "save_job_analysis": frozenset({"analyze_skill_gap", "propose_learning_plan"}),
    "save_career_report": frozenset({"generate_career_report"}),
    "save_profile_proposal": frozenset({"propose_profile_update"}),
}
DRAFTS = frozenset().union(*DRAFT_SOURCES.values())
WRITE_SPECS = (
    (save_career_document, "Save a reviewed career document after user approval.",
     {"result_id": _ID}, ["result_id"]),
    (save_job_analysis, "Save a reviewed job analysis and its learning plan after user approval.",
     {"result_id": _ID}, ["result_id"]),
    (save_profile_proposal, "Save a reviewed profile proposal pending a separate decision.",
     {"result_id": _ID}, ["result_id"]),
    (update_learning_progress, "Update a saved plan stage after user approval.",
     {"plan_id": _ID, **ProgressCreate.model_json_schema()["properties"]},
     ["plan_id", "skill", "stage", "expected_revision"]),
    (activate_career_learning, "Activate one career-learning step through the shared weekly "
     "resource ledger after user approval.", {
        "learning_id": _ID, "goal_id": _ID,
        "title": {"type": "string", "minLength": 1, "maxLength": 500},
        "planned_minutes": {"type": "integer", "minimum": 1, "maximum": 10_080},
        "week_start": {"type": "string", "minLength": 10, "maxLength": 10},
        "revisions": _REVISIONS,
    }, ["learning_id", "goal_id", "title", "planned_minutes", "week_start", "revisions"]),
)
WRITES = frozenset({"save_career_report", *(handler.__name__ for handler, *_ in WRITE_SPECS)})
MODEL_TOOLS = frozenset({
    "get_job_requirements", "analyze_skill_gap", "propose_learning_plan",
    "generate_career_report", "propose_profile_update",
})
