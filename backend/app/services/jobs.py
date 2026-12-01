import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.evidence import Evidence
from app.models.job_analysis import JobAnalysis
from app.models.profile import ProfileItem
from app.runtime.store import check_write_scope, read_scope
from app.schemas.job import JobSelfAssessment, MatchCoverage
from app.services.job_requirements import (
    extract_requirements_with_fallback,
    normalize_skill,
)
from app.services.learning_path import build_learning_path
from app.services.profile import read_profile


def classify_match(level: int, evidence_ids: list[str], minimum_level: int = 3) -> str:
    if not evidence_ids:
        return "unknown"
    return "strong" if level >= minimum_level else "partial"


def match_requirements(
    requirements: list[dict], profile: list[ProfileItem], valid_ids: set[str],
    confirmed_gaps: frozenset[str] = frozenset(),
) -> tuple[list[dict], float]:
    skills: dict[str, tuple[ProfileItem, list[str]]] = {}
    for item in profile:
        if item.category != "skill" or (
            isinstance(item.details, dict)
            and item.details.get("strength_method") == "unreviewed_quote_candidate_v1"
            and item.details.get("source") != "confirmed_user_update"
        ):
            continue
        name = normalize_skill(item.name).casefold()
        evidence_ids = sorted(set(item.evidence_ids) & valid_ids)
        previous = skills.get(name)
        if evidence_ids and (
            previous is None
            or (item.level, item.confidence) > (previous[0].level, previous[0].confidence)
        ):
            skills[name] = item, evidence_ids

    matches: list[dict] = []
    earned: dict[str, float] = {}
    possible: dict[str, float] = {}
    for requirement in requirements:
        if requirement.get("category", "skill") != "skill":
            continue
        weight = 1.0 if requirement["priority"] == "required" else 0.5
        group = requirement.get("alternative_group") or requirement["name"].casefold()
        possible[group] = max(possible.get(group, 0), weight)
        skill = skills.get(requirement["name"].casefold())
        if requirement["name"].casefold() in confirmed_gaps:
            matches.append({**requirement, "status": "gap", "evidence_ids": [],
                            "assessment_source": "user_confirmed"})
            continue
        if skill is None:
            matches.append({**requirement, "status": "unknown", "evidence_ids": []})
            continue
        item, evidence_ids = skill
        status = classify_match(item.level, evidence_ids, requirement.get("minimum_level", 3))
        contribution = weight * (1.0 if status == "strong" else 0.65)
        earned[group] = max(earned.get(group, 0), contribution)
        matches.append({
            **requirement, "status": status, "level": item.level,
            "confidence": item.confidence, "evidence_ids": evidence_ids,
        })
    score = round(100 * sum(earned.values()) / sum(possible.values()), 1) if possible else 0.0
    return matches, score


def job_analysis_is_current(
    analysis: JobAnalysis, profile: list[ProfileItem], valid_ids: set[str]
) -> bool:
    method = analysis.report.get("match_method")
    if analysis.privacy_redacted or method not in {
        "weighted_requirements_v2", "weighted_requirements_v3",
    }:
        return False
    assessment = JobSelfAssessment.model_validate(analysis.report.get("self_assessment") or {})
    matches, score = match_requirements(
        analysis.requirements, profile, valid_ids, _confirmed_names(assessment),
    )
    if method == "weighted_requirements_v2":
        matches = [
            {**item, "status": "gap"} if item["status"] == "unknown" else item for item in matches
        ]
    return analysis.matches == matches and analysis.score == score


async def analyze_job(
    session: AsyncSession,
    *,
    user_id: str,
    title: str,
    jd_text: str,
    weekly_hours: int,
    self_assessment: dict | None = None,
) -> JobAnalysis:
    generation = await read_scope(session, user_id)
    profile, valid_ids = await job_inputs(session, user_id)
    requirements, extraction = await extract_requirements_with_fallback(jd_text)
    values = prepare_analysis(
        profile, valid_ids, title, jd_text, weekly_hours, requirements, extraction, self_assessment,
    )
    await check_write_scope(session, user_id, expected=generation)
    analysis = await persist_analysis(session, user_id, values)
    await session.commit()
    await session.refresh(analysis)
    return analysis


async def job_inputs(session: AsyncSession, user_id: str) -> tuple[list[ProfileItem], set[str]]:
    profile = await read_profile(session, user_id)
    if not profile:
        raise ValueError("Build the user profile before analyzing a job")
    referenced_ids = {evidence_id for item in profile for evidence_id in item.evidence_ids}
    valid_ids = (
        set(
            await session.scalars(
                select(Evidence.id).where(
                    Evidence.user_id == user_id, Evidence.id.in_(referenced_ids)
                )
            )
        )
        if referenced_ids
        else set()
    )
    return profile, valid_ids


def _confirmed_names(assessment: JobSelfAssessment) -> frozenset[str]:
    return frozenset(normalize_skill(name).casefold() for name in assessment.confirmed_gaps)


_DEGREE_LEVELS = ("associate", "bachelor", "master", "doctorate")
_DEGREES = (
    r"大专|专科|\bassociate\b", r"本科|\bbachelor\b",
    r"硕士|\bmaster\b", r"博士|\b(?:doctorate|phd)\b",
)


def _qualification(row: dict, education: str | None) -> dict:
    quote = row.get("raw_quote", row["name"])
    status = "unknown"
    thresholds = [
        index for index, pattern in enumerate(_DEGREES) if re.search(pattern, quote, re.I)
    ]
    # A degree alone can only settle a simple education requirement. Mixed
    # clauses, specific fields, certifications and years require human review.
    if education and len(thresholds) == 1 and re.search(
        r"以上|及以上|最低|至少|\bat least\b|\bminimum\b", quote, re.I,
    ) and not re.search(r"专业|经验|证书|仅|学位.*或|\b(?:experience|field|only)\b", quote, re.I):
        status = "met" if _DEGREE_LEVELS.index(education) >= thresholds[0] else "not_met"
    return {
        "requirement_id": row["id"], "name": row["name"], "quote": quote,
        "status": status, "priority": row["priority"],
        "source": "user_reported" if status != "unknown" else "manual_review",
    }


def prepare_analysis(
    profile: list[ProfileItem], valid_ids: set[str], title: str, jd_text: str, weekly_hours: int,
    requirements: list[dict], extraction: dict,
    self_assessment: dict | None = None,
) -> dict:
    assessment = JobSelfAssessment.model_validate(self_assessment or {})
    matches, score = match_requirements(
        requirements, profile, valid_ids, _confirmed_names(assessment),
    )
    qualifications = [
        _qualification(row, assessment.education)
        for row in requirements if row.get("category") == "qualification"
    ]
    if not matches and not qualifications:
        raise ValueError("No scorable skills were identified in this JD; check extraction coverage")
    ordered_status = {"gap": 0, "unknown": 1, "partial": 2, "strong": 3}
    groups_of_matches: dict[str, dict] = {}
    for item in matches:
        group = item.get("alternative_group") or item["name"].casefold()
        previous = groups_of_matches.get(group)
        if previous is None or ordered_status[item["status"]] > ordered_status[previous["status"]]:
            groups_of_matches[group] = item
    effective_matches = list(groups_of_matches.values())
    gaps = [item for item in effective_matches if item["status"] == "gap"]
    unknown = [item for item in effective_matches if item["status"] == "unknown"]
    required_gaps = [item for item in gaps if item["priority"] == "required"]
    required_unknown = [item for item in unknown if item["priority"] == "required"]
    learning_path = build_learning_path(effective_matches, title=title, weekly_hours=weekly_hours)
    strengths = [item for item in matches if item["status"] in {"strong", "partial"}]
    required_qualifications = [row for row in qualifications if row["priority"] == "required"]
    groups = {row.get("alternative_group") or row["name"] for row in matches}
    assessed = {row.get("alternative_group") or row["name"] for row in strengths}
    if any(row["status"] == "not_met" for row in required_qualifications):
        recommendation = "已有自陈信息与至少一条必需资格不符，先核对招聘方是否接受等效条件"
    elif any(row["status"] == "unknown" for row in required_qualifications):
        recommendation = "先核对必需资格，再结合能力证据判断是否投递"
    elif required_gaps:
        recommendation = f"先补齐 {len(required_gaps)} 项必需能力缺口，再判断是否重点投递"
    elif required_unknown:
        recommendation = f"先核实 {len(required_unknown)} 项必需能力，补充经历或确认缺口"
    elif not matches:
        recommendation = "已提取资格条件，请核对职责和岗位要求"
    elif score >= 70:
        recommendation = "建议重点投递并针对缺口准备"
    else:
        recommendation = "建议先加强已有能力的证据，再重点投递"
    report = {
        "summary": f"按当前规则计算，与 {title} 的证据支持匹配分为 {score}%；这不是录用概率。",
        "strengths": strengths,
        "gaps": gaps,
        "recommendation": recommendation,
        "claim_policy": "匹配分反映材料能够支持的能力。无证据项待核实，明确缺口来自用户确认。",
        "requirement_extraction": extraction,
        "match_method": "weighted_requirements_v3",
        "match_coverage": MatchCoverage(
            assessed_groups=len(assessed), total_skill_groups=len(groups),
            coverage=round(len(assessed) / len(groups), 4), qualification_checks=qualifications,
        ).model_dump(),
        "required_gap_count": len(required_gaps),
        "required_unknown_count": len(required_unknown),
        "verification_items": unknown,
        "self_assessment": assessment.model_dump(),
        "weekly_hours": weekly_hours,
        "learning_path_method": "prerequisite_practice_v3",
    }
    return {
        "title": title, "jd_text": jd_text, "score": score, "requirements": requirements,
        "matches": matches, "gaps": gaps, "learning_path": learning_path, "report": report,
    }


async def persist_analysis(session: AsyncSession, user_id: str, values: dict) -> JobAnalysis:
    analysis = JobAnalysis(user_id=user_id, **values)
    session.add(analysis)
    await session.flush()
    return analysis
