import json
from collections import defaultdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm import get_llm_provider
from app.llm.provider import model_fallback
from app.models.assessment import AssessmentResult
from app.models.career_report import CareerReport
from app.models.evidence import Evidence
from app.models.job_analysis import JobAnalysis
from app.runtime.store import check_write_scope, read_scope
from app.services.citations import validated_citations
from app.services.jobs import job_analysis_is_current, supported_skills
from app.services.profile import read_profile
from app.services.profile_state import read_build_status


class StaleJobAnalysisError(ValueError):
    """The saved analysis no longer matches live profile evidence or the current rules."""


def _safe_inline(value: str) -> str:
    return " ".join(value.replace("#", "").split())


def _deterministic_actions(analysis: JobAnalysis) -> list[str]:
    actions = [
        f"围绕 {_safe_inline(analysis.title)} 准备一版只包含可验证经历的项目介绍。",
        "逐项核对简历能力描述与 Evidence ID，删除无法回溯的泛化结论。",
    ]
    qualifiers = analysis.report.get("match_coverage", {}).get("qualification_checks", [])
    verification = analysis.report.get("verification_items", analysis.gaps)
    if any(item.get("priority", "required") == "required" and item["status"] != "met"
           for item in qualifiers):
        actions.append("向招聘方确认必需资格与可接受的等效条件。")
    elif verification:
        actions.append(f"先核实 {verification[0]['name']}，用对应项目、职责或成果补充证据。")
    elif analysis.gaps:
        actions.append(f"优先补齐 {analysis.gaps[0]['name']}，完成最小项目并沉淀新 Evidence。")
    else:
        actions.append("选择一个真实岗位投递，并用面试反馈继续校准长期画像。")
    return actions


async def _generate_narrative(
    context: dict[str, Any], allowed_ids: set[str], *, provider=None,
) -> tuple[dict, dict]:
    provider = provider or get_llm_provider("analysis")
    score = context["score"]
    pitch = (
        f"我正在核对 {context['target_role']} 的招聘资格和可接受的等效条件。"
        if score is None
        else f"我将结合现有经历说明与 {context['target_role']} 相关的能力，"
             "并逐项说明尚待核实的要求。"
    )
    fallback = {
        "executive_summary": context["summary"],
        "interview_pitch": pitch,
        "action_suggestions": context["actions"],
        "cited_evidence_ids": [],
    }
    diagnostics = provider.diagnostics
    if diagnostics["provider"] == "demo":
        return fallback, diagnostics
    schema = {
        "type": "object",
        "required": [
            "executive_summary",
            "interview_pitch",
            "action_suggestions",
            "cited_evidence_ids",
        ],
        "properties": {
            "executive_summary": {"type": "string"},
            "interview_pitch": {"type": "string"},
            "action_suggestions": {"type": "array", "items": {"type": "string"}},
            "cited_evidence_ids": {"type": "array", "items": {"type": "string"}},
        },
    }
    try:
        generated = await provider.generate_json(
            system_prompt=(
                "你是证据优先的职业报告编辑。只可改写已给事实，不得新增经历、技能或证据。"
                "缺口必须保留；行动建议必须可执行。"
            ),
            user_prompt=json.dumps(context, ensure_ascii=False),
            schema=schema,
            operation="career_report",
        )
        summary = str(generated["executive_summary"]).strip()
        pitch = str(generated["interview_pitch"]).strip()
        actions = [
            str(item).strip()
            for item in generated.get("action_suggestions", [])
            if str(item).strip()
        ]
        if not summary or not pitch:
            raise ValueError("Model report narrative is empty")
        cited = validated_citations(
            [summary, pitch, *actions], generated.get("cited_evidence_ids", []), allowed_ids
        )
        return {
            "executive_summary": fallback["executive_summary"],
            "interview_pitch": fallback["interview_pitch"],
            "action_suggestions": actions or fallback["action_suggestions"],
            "cited_evidence_ids": cited,
        }, diagnostics
    except Exception as exc:
        return fallback, model_fallback(provider, exc, "career_report")


def _render_markdown(title: str, version: int, content: dict[str, Any]) -> str:
    profile = content["profile"]
    capabilities = content["core_capabilities"]
    evidence = content["evidence_catalog"]
    matches = content["job_matching"]
    gaps = [item for item in content["skill_gaps"]
            if item.get("assessment_source") == "user_confirmed"]
    verification = content.get("verification_items", [
        item for item in matches if item["status"] in {"gap", "unknown"}
    ])
    path = content["learning_path"]
    actions = content["action_plan"]
    score = content["career_direction"]["match_score"]
    match_text = f"{score}%" if score is not None else "不适用"

    lines = [
        f"# {_safe_inline(title)}",
        "",
        f"> CareerLens Report v{version} · Evidence-grounded",
        "",
        content["executive_summary"],
        "",
        "## 01 个人职业画像",
        "",
    ]
    for category, names in profile.items():
        lines.append(f"- **{category}**：{'、'.join(names)}")
    lines.extend(["", "## 02 核心能力", ""])
    for item in capabilities:
        ids = "、".join(item["evidence_ids"])
        lines.append(
            f"- **{item['name']}**：Level {item['level']} / "
            f"置信度 {item['confidence']:.0%} / Evidence {ids}"
        )
    lines.extend(["", "## 03 项目与经历证据", ""])
    for item in evidence:
        lines.append(
            f"- `{item['id']}` · {item['source_type']} · {_safe_inline(item['source_name'])}"
        )
    lines.extend(
        [
            "",
            "## 04 推荐就业方向",
            "",
            f"- 目标方向：**{content['career_direction']['primary_role']}**",
            f"- 技能证据匹配分：**{match_text}**",
            "",
            "## 05 目标岗位匹配",
            "",
        ]
    )
    for item in matches:
        ids = "、".join(item["evidence_ids"]) or "暂无"
        label = {"strong": "有证据支持", "partial": "部分支持"}.get(item["status"], "待核实")
        if item.get("assessment_source") == "user_confirmed":
            label = "用户确认缺口"
        lines.append(f"- **{item['name']}**：{label}（Evidence：{ids}）")
    for item in content.get("qualification_checks", []):
        label = {"met": "自陈符合", "not_met": "自陈暂不符合", "unknown": "待核对"}
        lines.append(f"- 招聘资格 {_safe_inline(item['name'])}：{label[item['status']]}")
    lines.extend(["", "## 06 待核实事项与确认缺口", ""])
    lines.extend([f"- 待核实 **{item['name']}**，可补充相关经历。" for item in verification])
    lines.extend([f"- 确认缺口 **{item['name']}**，按学习路线练习。" for item in gaps])
    if not gaps and not verification:
        lines.append("- 当前 JD 无待核实技能或已确认缺口。")
    lines.extend(["", "## 07 个性化学习路线", ""])
    for item in path:
        lines.append(
            f"{item['stage']}. **{item['skill']}**（预计 {item['weeks']} 周）："
            f"{item['goal']}"
        )
    if not path:
        lines.append("- 维持项目实践，并用新的岗位反馈持续更新画像。")
    lines.extend(["", "## 08 求职行动建议", ""])
    lines.extend([f"- {item}" for item in actions])
    lines.extend(["", "### 面试表达", "", content["interview_pitch"], ""])
    if explorations := content.get("self_exploration"):
        lines.extend(["", "## 自我探索记录", "", "以下为本人选入报告的自评，不计入岗位分。"])
        for item in explorations:
            lines.append(f"- {_safe_inline(item['instrument'])} · {_safe_inline(item['version'])}")
            lines.append(f"  - {json.dumps(item['scores'], ensure_ascii=False)}")
    if note := content.get("user_note"):
        lines.extend(["", "## 本人备注", "", note])
    return "\n".join(lines)


async def generate_report(
    session: AsyncSession, *, user_id: str, job_analysis_id: str,
    assessment_result_ids: list[str] | None = None,
) -> CareerReport:
    generation = await read_scope(session, user_id)
    content, title, diagnostics = await draft_report(
        session, user_id=user_id, job_analysis_id=job_analysis_id,
        assessment_result_ids=assessment_result_ids,
    )
    await check_write_scope(session, user_id, expected=generation)
    record = await persist_report(
        session, user_id=user_id, job_analysis_id=job_analysis_id, title=title,
        content=content, diagnostics=diagnostics,
    )
    await session.commit()
    await session.refresh(record)
    return record


async def draft_report(
    session: AsyncSession, *, user_id: str, job_analysis_id: str, provider=None,
    inputs: tuple[dict, dict, str] | None = None,
    assessment_result_ids: list[str] | None = None,
) -> tuple[dict, str, dict]:
    context, content, title = inputs or await report_inputs(
        session, user_id=user_id, job_analysis_id=job_analysis_id,
        assessment_result_ids=assessment_result_ids,
    )
    narrative, diagnostics = await _generate_narrative(
        context, set(context["evidence_ids"]), provider=provider,
    )
    return report_content(content, narrative), title, diagnostics


async def report_inputs(
    session: AsyncSession, *, user_id: str, job_analysis_id: str,
    assessment_result_ids: list[str] | None = None,
) -> tuple[dict, dict, str]:
    analysis = await session.get(JobAnalysis, job_analysis_id)
    if analysis is None or analysis.user_id != user_id:
        raise ValueError("Job analysis not found for this user")
    profile_dependency = analysis.report.get("profile_dependency", True)
    profile = await read_profile(session, user_id) if profile_dependency else []

    referenced_ids = sorted({value for item in profile for value in item.evidence_ids})
    evidence_records = list(
        await session.scalars(
            select(Evidence).where(Evidence.user_id == user_id, Evidence.id.in_(referenced_ids))
        )
    )
    evidence_by_id = {item.id: item for item in evidence_records}
    freshness = await read_build_status(session, user_id) if profile_dependency else None
    if not job_analysis_is_current(analysis, profile, set(evidence_by_id), freshness):
        raise StaleJobAnalysisError("Job analysis is out of date. Analyze the JD again.")
    skills = list(supported_skills(profile, set(evidence_by_id)).values())
    grounded_experience = [
        (item, sorted(set(item.evidence_ids) & evidence_by_id.keys()))
        for item in profile if item.category == "experience"
        and set(item.evidence_ids) & evidence_by_id.keys()
    ]
    grouped: dict[str, list[str]] = defaultdict(list)
    for item, _ in [*skills, *grounded_experience]:
        grouped[item.category].append(item.name)

    actions = _deterministic_actions(analysis)
    context = {
        "target_role": analysis.title,
        "score": analysis.report.get("skill_match_score"),
        "summary": analysis.report["summary"],
        "skills": [item.name for item, _ in skills],
        "matches": analysis.matches,
        "gaps": analysis.gaps,
        "verification": analysis.report.get("verification_items", analysis.gaps),
        "learning_path": analysis.learning_path,
        "actions": actions,
        "qualification_checks": analysis.report["match_coverage"]["qualification_checks"],
        "evidence_ids": sorted(evidence_by_id),
    }
    selected = list(dict.fromkeys(assessment_result_ids or []))
    results = {}
    if selected:
        results = {row.id: row for row in await session.scalars(select(AssessmentResult).where(
            AssessmentResult.user_id == user_id, AssessmentResult.id.in_(selected),
            AssessmentResult.consent.is_(True),
        ))}
        if set(selected) != results.keys():
            raise ValueError("A selected self-exploration result is no longer available")
    content = {
        "assessment_result_ids": selected,
        "self_exploration": [{
            "instrument": results[id].instrument, "version": results[id].version,
            "scores": results[id].result_json.get("scores", {}),
        } for id in selected],
        "profile": dict(grouped),
        "core_capabilities": [
            {
                "name": item.name,
                "category": item.category,
                "level": item.level,
                "confidence": item.confidence,
                "evidence_ids": evidence_ids,
            }
            for item, evidence_ids in [*skills, *grounded_experience]
        ],
        "evidence_catalog": [
            {
                "id": evidence_id,
                "source_type": evidence_by_id[evidence_id].source_type,
                "source_name": evidence_by_id[evidence_id].source_name,
            }
            for evidence_id in referenced_ids
            if evidence_id in evidence_by_id
        ],
        "career_direction": {
            "primary_role": analysis.title,
            "profile_target_roles": [
                item.name for item in profile if item.category == "target_role"
            ],
            "match_score": analysis.report.get("skill_match_score"),
            "recommendation": analysis.report["recommendation"],
        },
        "job_matching": analysis.matches,
        "qualification_checks": analysis.report.get("match_coverage", {}).get(
            "qualification_checks", [],
        ),
        "skill_gaps": analysis.gaps,
        "verification_items": analysis.report.get("verification_items", analysis.gaps),
        "learning_path": analysis.learning_path,
        "claim_policy": analysis.report["claim_policy"],
    }
    return context, content, f"{analysis.title} · 个人职业报告"[:255]


def report_content(content: dict, narrative: dict) -> dict:
    return {
        **content,
        "action_plan": narrative["action_suggestions"],
        "executive_summary": narrative["executive_summary"],
        "interview_pitch": narrative["interview_pitch"],
        "referenced_evidence_ids": narrative["cited_evidence_ids"],
    }


def preview_markdown(title: str, content: dict) -> str:
    """Display the exact report sections before a version is allocated."""
    return _render_markdown(title, 0, content).replace(
        "CareerLens Report v0 · Evidence-grounded", "CareerLens Report · 待保存", 1,
    )


async def persist_report(
    session: AsyncSession, *, user_id: str, job_analysis_id: str, title: str,
    content: dict, diagnostics: dict, is_stale: bool = False,
) -> CareerReport:
    # Version allocation is a max(version)+1 read followed by an insert. Under
    # concurrent generation two requests can read the same max; the unique
    # (user_id, version) constraint turns that race into an IntegrityError,
    # which we retry with a freshly computed version (bounded attempts).
    last_error: IntegrityError | None = None
    for _attempt in range(5):
        latest_version = await session.scalar(
            select(func.max(CareerReport.version)).where(CareerReport.user_id == user_id)
        )
        version = int(latest_version or 0) + 1
        record = CareerReport(
            user_id=user_id,
            job_analysis_id=job_analysis_id,
            version=version,
            title=title,
            content=content,
            markdown=_render_markdown(title, version, content),
            model_diagnostics=diagnostics,
            is_stale=is_stale,
        )
        try:
            async with session.begin_nested():
                session.add(record)
                await session.flush()
        except IntegrityError as exc:
            # The failed INSERT poisoned this object's identity; expunge it so
            # the next attempt can add a clean one.
            if record in session:
                session.expunge(record)
            last_error = exc
            continue
        return record
    raise RuntimeError("Could not allocate a unique report version") from last_error


async def edit_report_actions(
    session: AsyncSession, user_id: str, report_id: str, *, actions: list[str], note: str,
) -> CareerReport:
    await check_write_scope(session, user_id)
    source = await session.get(CareerReport, report_id, populate_existing=True)
    if source is None or source.user_id != user_id or source.privacy_redacted:
        raise LookupError("Career report no longer available")
    content = {**source.content, "action_plan": actions, "user_note": note}
    result = await persist_report(
        session, user_id=user_id, job_analysis_id=source.job_analysis_id, title=source.title,
        content=content, diagnostics=source.model_diagnostics, is_stale=source.is_stale,
    )
    await session.commit()
    await session.refresh(result)
    return result


async def list_reports(
    session: AsyncSession, *, user_id: str, limit: int = 20
) -> list[CareerReport]:
    result = await session.scalars(
        select(CareerReport)
        .where(CareerReport.user_id == user_id, CareerReport.privacy_redacted.is_(False))
        .order_by(CareerReport.created_at.desc(), CareerReport.version.desc())
        .limit(limit)
    )
    return list(result)
