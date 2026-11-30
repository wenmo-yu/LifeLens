"""Career domain reads and drafts for the Agent gateway."""

from sqlalchemy import select

from app.llm.provider import DemoProvider
from app.models.agent import AgentArtifact, AgentToolResult
from app.models.career_report import CareerReport
from app.models.evidence import Evidence
from app.models.job_analysis import JobAnalysis
from app.models.learning import LearningProgress, SavedJob
from app.runtime.store import DELETION, read_scope
from app.services.job_requirements import extract_requirements_with_fallback
from app.services.jobs import job_analysis_is_current, job_inputs, prepare_analysis
from app.services.profile_updates import draft_changes
from app.services.reports import draft_report, persist_report
from app.wiki.search import search_wiki_pages

DOMAIN_RULES = DemoProvider()


def text_arg(args: dict, key: str, maximum: int) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
        raise ValueError(f"{key} must contain 1–{maximum} characters")
    return value.strip()


async def get_evidence(session, user_id, args, _context):
    evidence_id = text_arg(args, "evidence_id", 36)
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


async def get_job_requirements(_session, _user_id, args, _context):
    requirements, extraction = await extract_requirements_with_fallback(
        text_arg(args, "jd_text", 16_000), provider=DOMAIN_RULES,
    )
    return {"requirements": requirements, "extraction": extraction}


async def _analysis(session, user_id, analysis_id, profile, valid_ids):
    row = await session.scalar(select(JobAnalysis).where(
        JobAnalysis.id == analysis_id, JobAnalysis.user_id == user_id,
    ))
    if row is None or row.privacy_redacted:
        raise ValueError("Job analysis not found")
    if not job_analysis_is_current(row, profile, valid_ids):
        raise ValueError("Job analysis is out of date. Analyze the JD again.")
    return row


def _analysis_result(row):
    return {
        "analysis_id": row.id, "title": row.title, "score": row.score,
        "matches": row.matches, "gaps": row.gaps, "summary": row.report["summary"],
    }


async def get_job_analysis(session, user_id, args, _context):
    analysis_id = text_arg(args, "analysis_id", 36)
    profile, valid_ids = await job_inputs(session, user_id)
    return _analysis_result(await _analysis(session, user_id, analysis_id, profile, valid_ids))


async def compare_jobs(session, user_id, args, _context):
    ids = args.get("analysis_ids")
    if not isinstance(ids, list) or not 2 <= len(ids) <= 3:
        raise ValueError("analysis_ids must contain 2–3 saved analyses")
    ids = [text_arg({"id": item}, "id", 36) for item in ids]
    if len(set(ids)) != len(ids):
        raise ValueError("Provide distinct analysis IDs")
    profile, valid_ids = await job_inputs(session, user_id)
    return {"jobs": [_analysis_result(
        await _analysis(session, user_id, item, profile, valid_ids),
    ) for item in ids]}


async def _job_draft(session, user_id, args):
    title = text_arg(args, "title", 255)
    jd = text_arg(args, "jd_text", 16_000)
    hours = args.get("weekly_hours", 6)
    if type(hours) is not int or not 1 <= hours <= 40:
        raise ValueError("weekly_hours must be an integer from 1 to 40")
    profile, valid_ids = await job_inputs(session, user_id)
    requirements, extraction = await extract_requirements_with_fallback(jd, provider=DOMAIN_RULES)
    return prepare_analysis(profile, valid_ids, title, jd, hours, requirements, extraction)


async def analyze_skill_gap(session, user_id, args, _context):
    result = await _job_draft(session, user_id, args)
    return {"score": result["score"], "gaps": result["gaps"], "matches": result["matches"]}


async def get_learning_plan(session, user_id, args, _context):
    analysis_id = text_arg(args, "analysis_id", 36)
    profile, valid_ids = await job_inputs(session, user_id)
    row = await _analysis(session, user_id, analysis_id, profile, valid_ids)
    return {"analysis_id": row.id, "learning_path": row.learning_path}


async def propose_learning_plan(session, user_id, args, _context):
    result = await _job_draft(session, user_id, args)
    return {"draft": True, "learning_path": result["learning_path"]}


async def get_learning_progress(session, user_id, args, _context):
    plan_id = text_arg(args, "plan_id", 128)
    rows = await session.scalars(select(LearningProgress).where(
        LearningProgress.user_id == user_id, LearningProgress.plan_id == plan_id,
    ).order_by(LearningProgress.stage).limit(50))
    return {"plan_id": plan_id, "items": [{
        "skill": row.skill, "stage": row.stage, "status": row.status,
        "actual_hours": row.actual_hours, "evidence_ids": row.evidence_ids,
    } for row in rows]}


async def generate_career_report(session, user_id, args, _context):
    analysis_id = text_arg(args, "analysis_id", 36)
    content, title, _ = await draft_report(
        session, user_id=user_id, job_analysis_id=analysis_id, provider=DOMAIN_RULES,
    )
    return {"draft": True, "analysis_id": analysis_id, "title": title, "report": content}


async def propose_profile_update(_session, _user_id, args, _context):
    changes = await draft_changes(text_arg(args, "message", 2000), provider=DOMAIN_RULES)
    return {"draft": True, "changes": changes}


async def list_saved_jobs(session, user_id, _args, _context):
    rows = await session.scalars(select(SavedJob).where(
        SavedJob.user_id == user_id,
    ).order_by(SavedJob.created_at.desc(), SavedJob.id).limit(15))
    return {"jobs": [{"saved_job_id": row.id, "title": row.title} for row in rows]}


async def get_saved_job(session, user_id, args, _context):
    row = await session.scalar(select(SavedJob).where(
        SavedJob.user_id == user_id, SavedJob.id == text_arg(args, "saved_job_id", 36),
    ))
    if row is None:
        raise ValueError("Saved job not found")
    return {"saved_job_id": row.id, "title": row.title, "jd_text": row.jd_text}


async def _recent_analyses(session, user_id):
    rows = await session.scalars(select(JobAnalysis).where(
        JobAnalysis.user_id == user_id,
    ).order_by(JobAnalysis.created_at.desc(), JobAnalysis.id).limit(20))
    return [row for row in rows if not row.privacy_redacted]


async def list_job_analyses(session, user_id, _args, _context):
    return {"jobs": [
        {"analysis_id": row.id, "title": row.title, "score": row.score}
        for row in await _recent_analyses(session, user_id)
    ]}


async def list_learning_plans(session, user_id, _args, _context):
    analyses = await _recent_analyses(session, user_id)
    plan_ids = await session.scalars(select(LearningProgress.plan_id).where(
        LearningProgress.user_id == user_id,
    ).distinct().order_by(LearningProgress.plan_id).limit(20))
    return {
        "plans": [
            {"analysis_id": row.id, "title": row.title, "stages": len(row.learning_path)}
            for row in analyses if row.learning_path
        ],
        "progress_plan_ids": list(plan_ids),
    }


async def list_artifacts(session, user_id, _args, context):
    notes = await session.scalars(select(AgentArtifact).where(
        AgentArtifact.user_id == user_id, AgentArtifact.session_id == context.session_id,
    ).order_by(AgentArtifact.created_at.desc(), AgentArtifact.id).limit(10))
    reports = await session.scalars(select(CareerReport).where(
        CareerReport.user_id == user_id,
    ).order_by(CareerReport.version.desc()).limit(15))
    return {
        "notes": [{"artifact_id": row.id, "title": row.title} for row in notes],
        "reports": [
            {"report_id": row.id, "title": row.title, "version": row.version}
            for row in reports if not row.content.get("privacy_redacted")
        ],
    }


async def get_tool_result(session, user_id: str, session_id: str, result_id: str):
    if not isinstance(result_id, str) or not 1 <= len(result_id) <= 36:
        raise ValueError("Invalid tool result ID")
    epoch = await read_scope(session, user_id, DELETION)
    row = await session.scalar(select(AgentToolResult).where(
        AgentToolResult.id == result_id, AgentToolResult.user_id == user_id,
        AgentToolResult.session_id == session_id, AgentToolResult.input_epoch == epoch,
    ))
    if row is None:
        raise ValueError("Tool result not found")
    return row


async def read_tool_result(session, user_id, args, context):
    row = await get_tool_result(session, user_id, context.session_id, args.get("result_id"))
    node = row.data
    section = args.get("section")
    if section is None:
        return {"result_id": row.id, "sections": list(node)[:40]}
    section = text_arg(args, "section", 100)
    keys = section.split(".")
    if len(keys) > 2:
        raise ValueError("Use field or report.field")
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            raise ValueError("Tool result section not found")
        node = node[key]
    offset = args.get("offset", 0)
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a non-negative integer")
    if isinstance(node, (str, list)):
        page = 2200 if isinstance(node, str) else 5
        return {
            "section": section, "items": node[offset:offset + page],
            "next_offset": offset + page if len(node) > offset + page else None,
        }
    return {"section": section, "value": node}


async def save_report_draft(session, user_id, args, context):
    stored = await get_tool_result(session, user_id, context.session_id, args.get("result_id"))
    if stored.tool != "generate_career_report":
        raise ValueError("This result is not a career report draft")
    draft = stored.data
    content, title, diagnostics = await draft_report(
        session, user_id=user_id, job_analysis_id=draft["analysis_id"], provider=DOMAIN_RULES,
    )
    if title != draft["title"] or content != draft["report"]:
        raise ValueError("The report inputs changed. Generate a new draft.")
    report = await persist_report(
        session, user_id=user_id, job_analysis_id=draft["analysis_id"],
        title=title, content=content, diagnostics=diagnostics,
    )
    return {"report_id": report.id, "title": title, "version": report.version}


_ID = {"type": "string", "minLength": 1, "maxLength": 36}
_JD = {
    "title": {"type": "string", "minLength": 1, "maxLength": 255},
    "jd_text": {"type": "string", "minLength": 1, "maxLength": 16_000},
    "weekly_hours": {"type": "integer", "minimum": 1, "maximum": 40},
}
SPECS = (
    (list_saved_jobs, "List the user's recent saved jobs and IDs.", {}, []),
    (get_saved_job, "Read a saved job description.", {"saved_job_id": _ID}, ["saved_job_id"]),
    (list_job_analyses, "List recent job analyses and IDs.", {}, []),
    (list_learning_plans, "Discover learning paths and progress plan IDs.", {}, []),
    (list_artifacts, "List official reports and notes from this session.", {}, []),
    (read_tool_result, "Read a page of a stored tool result or list its sections.", {
        "result_id": _ID, "section": {"type": "string", "maxLength": 100},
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
    (get_learning_plan, "Read the learning path of a current saved job analysis.",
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
