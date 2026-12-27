"""Compatibility adapter for the pre-M1 chat analysis API.

The legacy routes keep their public shape, but every newly submitted analysis
creates an ``IntelligenceJob`` in the unified cognition kernel. Legacy tables
remain readable for historical tasks only; no new cognition is produced there.
"""

from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.conversations.archive import ArchiveError
from app.models.chat_archive import ChatArchiveMessage
from app.models.intelligence_job import IntelligenceJob, IntelligenceUnit
from app.services import chat_analysis as legacy
from app.services import personal_decision_model as gateway
from app.services.chat_analysis import job_view as legacy_job_view
from app.services.intelligence import analysis
from app.services.intelligence import source_refs as refs

MAX_LEGACY_REFS = 120
MIN_LEGACY_BUDGET = 500
MAX_LEGACY_BUDGET = 100_000


def _budget(selection) -> int:
    """Never silently clamp a budget: an out-of-range value is an explicit error."""
    value = int(getattr(selection, "budget", 0) or 0)
    if not MIN_LEGACY_BUDGET <= value <= MAX_LEGACY_BUDGET:
        raise ArchiveError("预算需在 500 到 100000 tokens 之间，请调整后重新预览")
    return value


def _target_dict() -> dict:
    target = gateway.model_target()
    if target is None:
        return {}
    return {
        "provider": target.provider, "model": target.model,
        "endpoint": target.endpoint, "max_output_tokens": target.max_output_tokens,
    }


async def refs_for_selection(
    db: AsyncSession, owner: str, selection, *, session_ids: list[str] | None = None,
    mode: str = "quick",
) -> tuple[list[dict], dict]:
    """Translate a legacy chat selection into verified, span-bound source refs."""
    from app.schemas.chat_archive import AnalysisSelection

    chosen: list[dict] = []
    public: dict = {
        "fingerprint": "", "target": _target_dict(), "eligible": 0,
        "selected": 0, "omitted": 0, "shards": 0, "samples": [],
        "budget": getattr(selection, "budget", 0), "estimated_cost": None,
        "purpose": "从已核对本人消息提取待审核认知",
        "sessions": [],
    }
    targets = session_ids or [str(selection.session_id)]
    public["sessions"] = list(targets)
    for session_id in targets:
        payload = AnalysisSelection(
            session_id=session_id,
            time_zone=selection.time_zone,
            budget=selection.budget,
            since=selection.since,
            until=selection.until,
            include_undated=selection.include_undated,
        )
        try:
            preview = await legacy.preview(db, owner, payload)
        except LookupError as exc:
            raise ArchiveError(str(exc)) from exc
        info = preview.public
        public["eligible"] += info.get("eligible", 0)
        public["selected"] += info.get("selected", 0)
        public["omitted"] += info.get("omitted", 0)
        public["shards"] += info.get("shards", 0)
        public["samples"].extend(info.get("samples", []))
        for group, _reserve in preview.shards:
            for message_id in group:
                message = await db.get(ChatArchiveMessage, message_id)
                if message is None:
                    continue
                text = message.text
                chosen.append({
                    "kind": "chat_message", "source_id": message.id,
                    "source_version": message.content_hash,
                    "span_start": 0, "span_end": len(text),
                    "span_hash": refs.span_hash(text, 0, len(text)),
                    "subject": "self", "role": "support",
                    "input_id": message.id, "origin_hint": info.get("purpose"),
                    "category": "self_report", "modality": "assertion",
                    "group_key": session_id,
                })
    if not chosen:
        raise ArchiveError("所选范围没有可分析的本人消息")
    public["omitted"] += max(0, len(chosen) - MAX_LEGACY_REFS)
    return chosen[:MAX_LEGACY_REFS], public


async def preview(db: AsyncSession, owner: str, selection, token_id: str | None = None) -> dict:
    """Read-only legacy preview backed by the unified manifest."""
    source_refs, public = await refs_for_selection(db, owner, selection)

    budget = _budget(selection)
    mode = getattr(selection, "mode", "quick")
    manifest = await analysis.preview(
        db, owner, refs=source_refs, level="L1", purpose="self",
        target=_target_dict(), budget=budget, token_id=token_id, mode=mode,
    )
    # The fingerprint is the user-visible authority they will confirm. It binds
    # the full source set, recipient, budget, token and deletion generation.
    public["fingerprint"] = manifest["fingerprint"]
    public["model_fingerprint"] = manifest["recipient"]
    excluded = manifest.get("excluded", [])
    public["excluded"] = excluded
    excluded_refs = sum(
        len(segment["refs"]) for segment in manifest["segments"] if segment.get("excluded")
    )
    public["selected"] = max(0, public["selected"] - excluded_refs)
    public["budget"] = budget
    return public


async def job_preview(db: AsyncSession, owner: str, selection, token_id: str | None = None) -> dict:
    """Read-only multi-session preview backed by the unified manifest."""
    source_refs, public = await refs_for_selection(
        db, owner, selection,
        session_ids=[str(item) for item in selection.session_ids],
        mode=getattr(selection, "mode", "quick"),
    )
    budget = _budget(selection)
    mode = getattr(selection, "mode", "quick")
    manifest = await analysis.preview(
        db, owner, refs=source_refs, level="L1", purpose="self",
        target=_target_dict(), budget=budget, token_id=token_id, mode=mode,
    )
    public["fingerprint"] = manifest["fingerprint"]
    public["model_fingerprint"] = manifest["recipient"]
    excluded = manifest.get("excluded", [])
    public["excluded"] = excluded
    excluded_refs = sum(
        len(segment["refs"]) for segment in manifest["segments"] if segment.get("excluded")
    )
    public["selected"] = max(0, public["selected"] - excluded_refs)
    public["budget"] = budget
    return public


async def _authorize(
    db: AsyncSession, actor, selection, fingerprint: str, request_key: str,
    *, session_ids: list[str] | None = None,
) -> dict:
    source_refs, _public = await refs_for_selection(
        db, actor.user_id, selection, session_ids=session_ids,
        mode=getattr(selection, "mode", "quick"),
    )
    budget = _budget(selection)
    current = await analysis.preview(
        db, actor.user_id, refs=source_refs, level="L1", purpose="self",
        target=_target_dict(), budget=budget, token_id=getattr(actor, "token_id", None),
        mode=getattr(selection, "mode", "quick"),
    )
    if current["fingerprint"] != fingerprint:
        raise analysis.AnalysisError("资料在预览后发生变化，请重新预览")
    job = await analysis.authorize(
        db, actor.user_id, request_key=request_key, preview_data=current,
        token_id=actor.token_id,
    )
    return await _legacy_run_view(job)


async def authorize(db: AsyncSession, actor, data) -> dict:
    return await _authorize(
        db, actor, data.selection, data.fingerprint, str(data.request_key)
    )


async def authorize_job(db: AsyncSession, actor, data) -> dict:
    return await _authorize(
        db, actor, data.selection, data.fingerprint, str(data.request_key),
        session_ids=[str(item) for item in data.selection.session_ids],
    )


def _legacy_status(state: str) -> str:
    return {
        "queued": "queued", "running": "running", "paused": "paused",
        "cancelled": "cancelled", "expired": "cancelled",
        "needs_reauthorize": "cancelled", "completed": "completed",
        "completed_with_exceptions": "partial_failed",
        "manual_only": "completed",
    }.get(state, state)


async def _legacy_run_view(job: dict) -> dict:
    state = _legacy_status(job["execution_state"])
    if job.get("review_state") == "pending" and state == "completed":
        state = "waiting_review"
    return {
        "id": job["id"], "status": state,
        "execution_status": _legacy_status(job["execution_state"]),
        "review_status": "pending" if job["review_state"] != "none" else "resolved",
        "budget_status": job["billing_state"], "revision": job["revision"],
        "budget": job["budget"], "reserved": 0, "charged": 0,
        "usage_unknown": 0, "remaining": job["budget"],
        "prompt_tokens": 0, "completion_tokens": 0,
        "purpose": "self", "selection": {}, "target": job.get("recipient"),
        "error": None, "created_at": job["created_at"], "expires_at": None,
        "progress": {}, "allowed_actions": [],
        "fingerprint": job["fingerprint"],
    }


async def job_view(db: AsyncSession, owner: str, job_id: str) -> dict:
    """Legacy job projection; historical legacy jobs still use the old reader."""
    if await db.get(IntelligenceJob, job_id) is None:
        job = await legacy.owned_job(db, owner, job_id)
        return await legacy.job_view(db, job)
    detail = await analysis.job_view(db, owner, job_id)
    view = await _legacy_run_view(detail)
    units = await analysis.job_units(db, owner, job_id)
    ledger = await analysis.job_ledger(db, owner, job_id)
    view.update({
        "sessions": len({unit["id"] for unit in units}),
        "processed_messages": sum(unit["target_count"] for unit in units),
        "progress": dict(Counter(unit["status"] for unit in units)),
        "reserved": ledger["reserved"],
        "remaining": max(0, ledger["budget"] - ledger["spent"]),
        "prompt_tokens": ledger["actual_in"],
        "completion_tokens": ledger["actual_out"],
        "charged": ledger["spent"],
        "selection": {"excluded": detail.get("excluded", [])},
    })
    progress = view["progress"]
    if progress and not any(progress.get(key) for key in ("completed", "covered")) and any(
        progress.get(key) for key in ("failed", "unknown")
    ):
        view["status"] = view["execution_status"] = "failed"
    state = detail["execution_state"]
    if state in ("queued", "running"):
        view["allowed_actions"] = ["pause", "cancel"]
    elif state in ("paused", "needs_reauthorize", "expired"):
        view["allowed_actions"] = ["resume", "cancel"]
    return view


async def job_page(db: AsyncSession, owner: str, offset: int, limit: int) -> list[dict]:
    """Legacy job list keeps historical old jobs visible alongside unified ones.

    Old rows are read-only history: they render via the old reader, while new
    jobs render through the unified projection. One ordered page keeps the
    historical deep links and the current task list consistent.
    """
    from app.models.chat_archive import ChatAnalysisJob as LegacyJob

    unified = (
        await db.scalars(
            select(IntelligenceJob).where(IntelligenceJob.user_id == owner)
        )
    ).all()
    legacy = (
        await db.scalars(select(LegacyJob).where(LegacyJob.user_id == owner))
    ).all()
    merged = [
        (row.created_at.isoformat() if row.created_at else "", row.id, "unified", row)
        for row in unified
    ] + [
        (row.created_at.isoformat() if row.created_at else "", row.id, "legacy", row)
        for row in legacy
    ]
    merged.sort(key=lambda item: (item[0], item[1]), reverse=True)
    result: list[dict] = []
    for _, row_id, kind, row in merged[offset:offset + limit]:
        if kind == "legacy":
            result.append(await legacy_job_view(db, row))
        else:
            result.append(await job_view(db, owner, row_id))
    return result


async def job_sessions(db: AsyncSession, owner: str, job_id: str) -> list[dict]:
    if await db.get(IntelligenceJob, job_id) is None:
        return await legacy.job_sessions(db, owner, job_id)
    units = await analysis.job_units(db, owner, job_id)
    jobs = await db.scalar(select(IntelligenceJob).where(IntelligenceJob.id == job_id))
    groups: dict[str, dict] = {}
    for unit in units:
        session_id = unit.get("group_key") or "unified"
        item = groups.setdefault(session_id, {
            "session_id": session_id, "status": "queued", "allocation": 0,
            "processed_messages": 0, "child_run_id": None,
        })
        item["allocation"] += min(600, jobs.budget)
        item["processed_messages"] += unit["target_count"]
        if unit["status"] in ("completed", "covered"):
            item["status"] = "completed"
        elif unit["status"] in ("failed", "unknown", "expired"):
            item["status"] = "partial_failed"
    return list(groups.values())


async def owned_job(db: AsyncSession, owner: str, key: str) -> str:
    job = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.id == key, IntelligenceJob.user_id == owner
        )
    )
    if job is None:
        await legacy.owned_job(db, owner, key)
    return owner


async def owned_run(db: AsyncSession, owner: str, key: str) -> str:
    return await owned_job(db, owner, key)


async def run_view(db: AsyncSession, owner: str, key: str) -> dict:
    return await job_view(db, owner, key)


async def run_page(db: AsyncSession, owner: str, offset: int, limit: int) -> list[dict]:
    """Legacy runs are per-session views; unified jobs may cover several sessions."""
    rows = await db.execute(
        select(IntelligenceUnit.job_id, IntelligenceUnit.group_key)
        .join(IntelligenceJob, IntelligenceJob.id == IntelligenceUnit.job_id)
        .where(IntelligenceJob.user_id == owner)
        .order_by(IntelligenceUnit.created_at.desc(), IntelligenceUnit.id)
        .offset(offset).limit(limit)
    )
    result = []
    for job_id, group_key in rows.all():
        view = await job_view(db, owner, job_id)
        view["session_id"] = group_key
        result.append(view)
    return result


async def control(db: AsyncSession, actor, key: str, action: str) -> dict:
    owner = await owned_job(db, actor.user_id, key)
    if action == "retry":
        result = await analysis.job_retry(db, owner, key)
    else:
        result = await analysis.job_control(db, owner, key, action)
    return await _legacy_run_view(result)


async def control_job(db: AsyncSession, actor, key: str, action: str) -> dict:
    return await control(db, actor, key, action)


async def coverage_page(db: AsyncSession, owner: str, offset: int, limit: int, status: str = ""):
    stmt = select(IntelligenceUnit)
    if status:
        stmt = stmt.where(IntelligenceUnit.status == status)
    rows = await db.scalars(
        stmt.order_by(IntelligenceUnit.created_at.desc()).offset(offset).limit(limit)
    )
    from app.models.intelligence_job import IntelligenceCoverage

    items = []
    for unit in rows.all():
        receipt = await db.scalar(
            select(IntelligenceCoverage).where(
                IntelligenceCoverage.user_id == owner,
                IntelligenceCoverage.coverage_key == unit.coverage_key,
            )
        )
        state = unit.status
        if receipt is not None and receipt.state == "success" and receipt.candidate_count == 0:
            state = "no_candidate"
        items.append({
            "id": unit.id, "status": state, "coverage_key": unit.coverage_key,
            "target_count": len(unit.target_refs), "created_at": unit.created_at.isoformat(),
        })
    return {"items": items, "total": sum(item["target_count"] for item in items)}


async def run_insights_page(db: AsyncSession, owner: str, offset: int, limit: int) -> dict:
    """One legacy receipt per executed unit, backed by unified coverage/Finding state."""
    from app.models.intelligence_job import IntelligenceJob
    from app.models.personal_finding import FindingCitation, FindingEffect, PersonalFinding

    rows = await db.execute(
        select(IntelligenceUnit, IntelligenceJob.id)
        .join(IntelligenceJob, IntelligenceJob.id == IntelligenceUnit.job_id)
        .where(IntelligenceJob.user_id == owner)
        .order_by(IntelligenceUnit.created_at.desc(), IntelligenceUnit.id)
        .offset(offset).limit(limit)
    )
    items = []
    for unit, job_id in rows.all():
        status = {
            "covered": "no_candidate", "completed": "pending",
            "failed": "failed", "unknown": "failed",
            "cancelled": "cancelled", "expired": "expired",
        }.get(unit.status, unit.status)
        # The real effect comes from the immutable FindingEffect receipt of this
        # unit's attempt, never inferred from status alone (K23). A covered unit
        # produced no call; a completed unit that only replayed an existing
        # finding is "reused", not "created".
        effect, effect_finding = "created", None
        if unit.status == "covered":
            effect = "reused"
        else:
            record = (await db.execute(
                select(FindingEffect.effect, FindingEffect.finding_id).where(
                    FindingEffect.user_id == owner,
                    FindingEffect.unit_id == unit.id,
                ).order_by(FindingEffect.created_at.desc()).limit(1)
            )).first()
            if record is not None:
                effect, effect_finding = record[0], record[1]
        finding = effect_finding
        if finding is None and unit.status == "completed":
            finding = await db.scalar(
                select(PersonalFinding.id).where(
                    PersonalFinding.user_id == owner,
                    PersonalFinding.id.in_(
                        select(FindingCitation.finding_id)
                    ),
                ).limit(1)
            )
        items.append({
            "finding_id": finding, "statement": None, "status": status,
            "effect": effect, "job_id": job_id, "unit_id": unit.id,
        })
    return {"items": items, "total": len(items)}


async def _finding_as_insight(db: AsyncSession, owner: str, row: dict) -> dict:
    from app.services.intelligence import findings as finding_service

    detail = await finding_service.detail(db, owner, row["id"])
    from app.models.personal_dependency import PersonalDependency

    targets = [
        {"kind": kind, "id": identifier}
        for kind, identifier in await db.execute(
            select(PersonalDependency.child_kind, PersonalDependency.child_id).where(
                PersonalDependency.owner_id == owner,
                PersonalDependency.parent_kind == "finding",
                PersonalDependency.parent_id == row["id"],
            )
        )
    ]
    return {
        "id": row["id"], "kind": detail.get("category", "self_report"),
        "statement": detail.get("statement", ""),
        "limitation": detail.get("limitation"), "status": detail.get("status"),
        "level": detail.get("quality_state", "experimental"),
        "temporal_scope": detail.get("applicability", "unknown"),
        "scene_scope": detail.get("scene_scope"),
        "evidence_revision": detail.get("evidence_revision", 1),
        "counter_evidence_count": 0, "revision": detail["revision"],
        "claim_id": detail.get("claim_id"), "targets": targets,
        "evidence_count": len(detail.get("citations", [])),
        "created_at": detail.get("created_at"), "history": [],
    }


async def insight_page(
    db: AsyncSession, owner: str, status: str, offset: int, limit: int
) -> list[dict]:
    """Legacy insight list reads the Finding authority, including history."""

    from app.models.personal_finding import PersonalFinding

    query = select(PersonalFinding).where(PersonalFinding.user_id == owner)
    if status:
        query = query.where(PersonalFinding.status == status)
    else:
        query = query.where(PersonalFinding.status != "withdrawn")
    rows = (await db.scalars(
        query.order_by(PersonalFinding.updated_at.desc(), PersonalFinding.id)
        .offset(offset).limit(limit)
    )).all()
    if not rows:
        return await legacy.insight_page(db, owner, status, offset, limit)
    return [await _finding_as_insight(db, owner, {
        "id": row.id, "category": "self_report",
    }) for row in rows]


async def insight_overview(db: AsyncSession, owner: str) -> dict:
    from sqlalchemy import func

    from app.models.personal_finding import PersonalFinding

    has_findings = await db.scalar(
        select(func.count(PersonalFinding.id)).where(PersonalFinding.user_id == owner)
    )
    if not has_findings:
        result = await legacy.insight_overview(db, owner)
        counts = result.get("insights", {})
        return {**result, "statuses": dict(counts), "total": sum(counts.values())}
    rows = await db.execute(
        select(PersonalFinding.status, func.count())
        .where(PersonalFinding.user_id == owner)
        .group_by(PersonalFinding.status)
    )
    counts = {status: count for status, count in rows.all()}
    statuses = {
        "needs_review": 0, "needs_revalidation": 0, "confirmed": 0,
        "rejected": 0, "withdrawn": 0,
    }
    statuses.update(counts)
    return {
        "insights": statuses,
        "levels": {"self_report": sum(counts.values())},
        "evidence_messages": sum(counts.values()),
        "analysed_sessions": 0,
        "needs_revalidation": statuses["needs_revalidation"],
        "statuses": counts,
        "total": sum(counts.values()),
    }


async def owned_insight(db: AsyncSession, owner: str, key: str) -> str:
    from app.models.personal_finding import PersonalFinding

    finding = await db.scalar(
        select(PersonalFinding).where(
            PersonalFinding.id == key, PersonalFinding.user_id == owner
        )
    )
    if finding is not None:
        return key
    row = await legacy.owned_insight(db, owner, key)
    return row.id


async def evidence(
    db: AsyncSession, owner: str, key: str, offset: int, limit: int
) -> list[dict]:
    """Resolve each Finding citation back to its authoritative source text."""
    from app.services.intelligence import findings as finding_service

    try:
        detail = await finding_service.detail(db, owner, key)
    except LookupError:
        return await legacy.evidence(db, owner, key, offset, limit)
    result = []
    for cite in detail.get("citations", [])[offset:offset + limit]:
        ref = {
            "kind": cite.get("source_kind"), "source_id": cite.get("source_id"),
            "source_version": cite.get("source_version"),
            "span_start": cite.get("span_start"), "span_end": cite.get("span_end"),
            "span_hash": cite.get("span_hash"),
            "identity_revision": cite.get("identity_revision"),
        }
        try:
            resolved = await refs.resolve(db, owner, ref)
            quote = resolved["text"][resolved["span_start"]:resolved["span_end"]]
        except (refs.RefError, ValueError, KeyError, TypeError):
            continue
        result.append({
            "message_id": cite.get("source_id"), "quote": quote,
            "role": cite.get("role"), "source_kind": cite.get("source_kind"),
            "state": cite.get("state"),
        })
    return result


async def decide(db: AsyncSession, owner: str, key: str, payload) -> dict:
    """Legacy review decision delegates to the unified confirmation transaction."""
    from app.services.intelligence import adoption
    from app.services.intelligence import findings as finding_service

    detail = await finding_service.detail(db, owner, key)
    decision = {
        "confirmed": "confirm", "rejected": "reject",
        "withdrawn": "withdraw", "reopen": "reopen",
    }[payload.status]
    result = await adoption.confirm_finding(
        db, owner,
        request_key=str(__import__("uuid").uuid4()),
        finding_id=key,
        expected_finding_revision=payload.revision,
        expected_statement_hash=getattr(payload, "statement_hash", None),
        decision=decision,
        approved_statement=getattr(payload, "statement", None),
        purposes=getattr(payload, "purposes", None) or [],
        applicability=getattr(payload, "applicability", "unknown"),
        valid_from=getattr(payload, "valid_from", None),
        valid_to=getattr(payload, "valid_to", None),
    )
    result["detail"] = detail
    return result


async def related(db: AsyncSession, owner: str, key: str) -> list[dict]:
    """Other Findings from the same owner, ordered by category/source proximity."""
    from sqlalchemy import and_

    from app.models.personal_finding import (
        FindingCitation,
        PersonalFinding,
        PersonalFindingVersion,
    )

    sources = await db.scalars(
        select(FindingCitation.source_id).where(
            FindingCitation.finding_id == key,
            FindingCitation.user_id == owner,
        )
    )
    source_ids = list(sources.all())
    detail = await db.scalar(
        select(PersonalFindingVersion.category)
        .where(
            PersonalFindingVersion.finding_id == key,
            PersonalFindingVersion.user_id == owner,
        )
        .order_by(PersonalFindingVersion.revision.desc())
        .limit(1)
    )
    query = (
        select(
            PersonalFinding.id, PersonalFindingVersion.statement,
            PersonalFindingVersion.category,
        )
        .join(
            PersonalFindingVersion,
            and_(
                PersonalFindingVersion.finding_id == PersonalFinding.id,
                PersonalFindingVersion.revision == PersonalFinding.current_revision,
            ),
        )
        .where(PersonalFinding.user_id == owner, PersonalFinding.id != key)
    )
    if source_ids:
        query = query.outerjoin(
            FindingCitation, FindingCitation.finding_id == PersonalFinding.id
        ).order_by(
            (PersonalFindingVersion.category == detail).desc(),
            FindingCitation.source_id.in_(source_ids).desc(),
        )
    rows = await db.execute(query.distinct().limit(20))
    return [{"id": row[0], "statement": row[1], "kind": row[2]} for row in rows.all()]


async def chat_insight_snapshot(
    db: AsyncSession, user_id: str, start, end, time_zone: str | None
) -> list[dict]:
    """Review snapshots read confirmed Findings, never the legacy insight table."""
    from datetime import UTC as _UTC
    from datetime import datetime as _dt
    from datetime import time as _time
    from datetime import timedelta as _delta
    from zoneinfo import ZoneInfo

    from sqlalchemy import func

    from app.models.chat_archive import ChatArchiveMessage
    from app.models.personal_finding import (
        FindingCitation,
        PersonalFinding,
        PersonalFindingVersion,
    )
    from app.models.personal_profile import PersonalClaim
    from app.services import personal_reflection as reflection

    zone = ZoneInfo(time_zone or "Asia/Shanghai")
    lower = _dt.combine(start, _time.min, zone).astimezone(_UTC)
    upper = _dt.combine(end + _delta(days=1), _time.min, zone).astimezone(_UTC)
    rows = await db.execute(
        select(PersonalFinding.id, func.min(ChatArchiveMessage.occurred_at), func.count())
        .select_from(PersonalFinding)
        .join(
            FindingCitation,
            FindingCitation.finding_id == PersonalFinding.id,
        )
        .join(
            ChatArchiveMessage,
            ChatArchiveMessage.id == FindingCitation.source_id,
        )
        .where(
            FindingCitation.source_kind == "chat_message",
            PersonalFinding.user_id == user_id,
            PersonalFinding.status == "confirmed",
            PersonalFinding.claim_id.isnot(None),
            ChatArchiveMessage.forgotten.is_(False),
            ChatArchiveMessage.occurred_at >= lower,
            ChatArchiveMessage.occurred_at < upper,
        )
        .group_by(PersonalFinding.id)
        .order_by(PersonalFinding.updated_at.desc(), PersonalFinding.id)
        .limit(12)
    )
    result: list[dict] = []
    for finding_id, occurred, count in rows.all():
        finding = await db.get(PersonalFinding, finding_id)
        version = await db.scalar(
            select(PersonalFindingVersion).where(
                PersonalFindingVersion.finding_id == finding_id,
                PersonalFindingVersion.revision == finding.current_revision,
            )
        )
        claim = await db.get(PersonalClaim, finding.claim_id)
        if claim is None or claim.deleted_at is not None or not reflection._exportable_claim(claim):
            continue
        result.append({
            "id": finding.id,
            "kind": version.category if version else "self_report",
            "statement": version.statement if version else "",
            "limitation": version.limitation if version else None,
            "level": version.quality_state if version else "experimental",
            "evidence_revision": version.evidence_revision if version else 1,
            "claim_id": finding.claim_id,
            "occurred_at": occurred.isoformat() if occurred else None,
            "evidence_count": count,
        })
    return result


async def project(db: AsyncSession, actor, key: str, data) -> dict:
    """Project a confirmed Finding into a planning/career target."""
    from app.ingestion.conversations.archive import ArchiveError
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, actor.user_id)
    except migration_service.OwnerMigrationRequired as exc:
        raise ArchiveError(str(exc)) from exc
    from app.schemas.personal_model import ExtractEdit, ExtractedItem
    from app.services import personal_dependency as dependency
    from app.services import personal_model_adoption as adoption_base
    from app.services import personal_profile as profile
    from app.services.intelligence import findings as finding_service

    detail = await finding_service.detail(db, actor.user_id, key)
    if (
        detail["revision"] != data.revision
        or detail["status"] != "confirmed"
        or not detail.get("claim_id")
    ):
        raise ArchiveError("请先核对并确认当前认知版本")
    claim = await profile.read_claim(db, actor.user_id, detail["claim_id"])
    if claim.approval_status != "confirmed" or not profile.allows_purpose(claim, "planning"):
        raise ArchiveError("请在个人档案中授权该陈述用于规划")
    category = detail.get("category")
    eligible = category == "goal" if data.kind == "goal" else category in {
        "experience", "self_report", "reflection"
    }
    if not eligible:
        raise ArchiveError("此认知类型不能应用到所选领域")
    proof = await evidence(db, actor.user_id, key, 0, 1)
    if not proof:
        raise ArchiveError("认知已失去原文依据")
    statement = (claim.excerpt or "").strip()
    if not statement or len(statement) > 500:
        raise ArchiveError("用于目标的陈述须为 1 至 500 字，请先编辑档案")
    candidate = ExtractedItem(
        source_id=proof[0]["message_id"], quote=proof[0]["quote"],
        text=statement, kind=data.kind,
    )
    fields = ExtractEdit(
        index=0,
        text=data.title if data.kind == "goal" else statement,
        event_date=data.target_date if data.kind == "goal" else None,
        career_section="project" if data.kind == "career" else None,
        career_title=data.title if data.kind == "career" else None,
    )
    target = await adoption_base.apply_candidate(db, actor, f"finding:{key}", candidate, fields)
    await dependency.register(
        db, actor.user_id, "finding", key, detail["revision"],
        target["kind"], target["id"], 1, "adopted_target",
    )
    await db.flush()
    target.setdefault("status", "draft")
    return target
