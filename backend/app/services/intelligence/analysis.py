"""M1.3 job preview, authorisation and pre-dispatch re-verification.

The three fingerprints are deliberately distinct (see ``fingerprints``):
coverage answers "processed?", authorization answers "may we still send this to
that recipient for this budget?", and the attempt fence answers "may this late
result still write?". Preview and authorisation never call the model.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.intelligence_job import IntelligenceJob, IntelligenceUnit
from app.runtime.store import DELETION, check_write_scope, read_scope
from app.services import intelligence_capability as capability
from app.services.intelligence import fingerprints as fp
from app.services.intelligence import segment as segmenter
from app.services.intelligence import source_refs

PIPELINE_VERSION = "m1-extraction-2"
PROMPT_VERSION = "m1-extract-prompt-2"
SCHEMA_VERSION = "m1-extract-schema-2"
REDACTION_POLICY = "m1-alias-redact-1"
JOB_TTL = timedelta(minutes=10)
DEFAULT_BUDGET = 4000
# L0 is manual-only: selecting exact source spans and confirming by the user.
# It never dispatches to an external model.
DISPATCHABLE_LEVELS = {"L1", "L2"}


class AnalysisError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


async def _verify_refs(db, owner: str, refs: list[dict]) -> list[dict]:
    verified = []
    for ref in refs:
        if ref.get("subject") != "self":
            raise AnalysisError("只有本人证据可以进入分析")
        resolved = await source_refs.resolve(db, owner, ref)
        verified.append({
            "input_id": str(ref.get("input_id") or len(verified)),
            "kind": resolved["kind"],
            "source_id": resolved["source_id"],
            "source_version": resolved["source_version"],
            "identity_revision": resolved.get("identity_revision"),
            "span_start": resolved["span_start"],
            "span_end": resolved["span_end"],
            "span_hash": resolved["span_hash"],
            "role": ref.get("role", "support"),
            "subject": "self",
            "category": ref.get("category", "self_report"),
            "modality": ref.get("modality", "assertion"),
            "group_key": ref.get("group_key"),
        })
    return verified


async def preview(
    db: AsyncSession,
    owner: str,
    *,
    refs: list[dict],
    level: str = "L1",
    purpose: str = "self",
    target: dict | None = None,
    token_id: str | None = None,
    budget: int = DEFAULT_BUDGET,
    report: dict | None = None,
) -> dict:
    """Build a frozen, fully-bound manifest. No model call is made here."""
    await check_write_scope(db, owner)
    if level not in ("L0", "L1", "L2"):
        raise AnalysisError("未知的能力等级")
    capability.require_capability(target or {}, level, report=report)
    if not 500 <= budget <= 100_000:
        raise AnalysisError("预算超出允许范围")
    verified = await _verify_refs(db, owner, refs)
    if not verified:
        raise AnalysisError("没有可分析的本人证据")
    recipient = fp.model_fingerprint(target)
    deletion_epoch = await read_scope(db, owner, DELETION)
    # Coverage key: material + model + policy, WITHOUT budget/authorization.
    coverage = segmenter.coverage_key(
        owner, target_refs=verified, context_refs=[], level=level, purpose=purpose,
        pipeline_version=PIPELINE_VERSION, prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION, model_fingerprint=recipient,
        redaction_policy=REDACTION_POLICY,
    )
    # Authorization fingerprint: the complete send authority, includes budget.
    auth_fp = fp.authorization_fingerprint(
        owner, target_refs=verified, purpose=purpose, budget=budget, level=level,
        token_id=token_id, recipient=recipient, pipeline_version=PIPELINE_VERSION,
        prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION,
        deletion_epoch=deletion_epoch,
    )
    segments = segmenter.segment(verified)
    return {
        "fingerprint": auth_fp,
        "authorization_fingerprint": auth_fp,
        "coverage_key": coverage,
        "level": level,
        "purpose": purpose,
        "target_refs": verified,
        "segments": segments,
        "recipient": recipient,
        "model_fingerprint": recipient,  # legacy alias for older preview clients
        "budget": budget,
        "token_id": token_id,
        "pipeline_version": PIPELINE_VERSION,
        "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION,
        "deletion_epoch": deletion_epoch,
        "dispatchable": level in DISPATCHABLE_LEVELS,
    }


async def authorize(
    db: AsyncSession,
    owner: str,
    *,
    request_key: str,
    preview_data: dict,
    token_id: str | None = None,
) -> dict:
    """Create a job and its units from a just-recomputed, verified preview."""
    await check_write_scope(db, owner)
    existing = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.user_id == owner, IntelligenceJob.request_key == request_key
        )
    )
    if existing is not None:
        return _job_view(existing)
    current = preview_data
    now = _now()
    job = IntelligenceJob(
        id=str(uuid4()), user_id=owner, request_key=request_key,
        fingerprint=current["authorization_fingerprint"],
        authorization_fingerprint=current["authorization_fingerprint"],
        level=current["level"],
        purpose=current["purpose"], target_fingerprint=current["recipient"],
        target_snapshot={"target_refs": current["target_refs"]},
        policy=PIPELINE_VERSION, prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION, pipeline_version=PIPELINE_VERSION,
        selection={"segments": len(current["segments"]), "coverage": current["coverage_key"]},
        manifest_hash=current["coverage_key"], token_id=token_id or current.get("token_id"),
        authorization_expiry=now + JOB_TTL,
        deletion_epoch=current["deletion_epoch"],
        execution_state="queued" if current["dispatchable"] else "manual_only",
        billing_state="available",
        revision=1, budget=current["budget"], created_at=now,
    )
    db.add(job)
    await db.flush()
    for position, segment in enumerate(current["segments"]):
        refs = segment["refs"]
        ck = segmenter.coverage_key(
            owner, target_refs=refs, context_refs=[], level=current["level"],
            purpose=current["purpose"], pipeline_version=PIPELINE_VERSION,
            prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION,
            model_fingerprint=current["recipient"],
            redaction_policy=REDACTION_POLICY,
        )
        db.add(IntelligenceUnit(
            id=str(uuid4()), job_id=job.id, user_id=owner, position=position,
            target_refs=refs, context_refs=[], context_hash=ck, coverage_key=ck,
            group_key=segment["group_key"], reserve_estimate=min(600, current["budget"]),
            status="queued" if current["dispatchable"] else "manual_only",
            fence="", created_at=now,
        ))
    await db.flush()
    return _job_view(job)


def verify_dispatch(
    db_owner: str,
    job: IntelligenceJob,
    live_target: dict | None,
) -> str | None:
    """Re-check the full send authority immediately before a model dispatch.

    Returns ``None`` when safe, otherwise a reason code. This is deliberately a
    pure check: the caller must abort dispatch on any non-None result.
    """
    from datetime import datetime as _dt

    if job.level not in DISPATCHABLE_LEVELS:
        return "l0_manual_only"
    if job.execution_state not in ("queued", "running"):
        return "job_not_dispatchable"
    if job.authorization_expiry is not None:
        expiry = job.authorization_expiry
        expiry = expiry.replace(tzinfo=UTC) if expiry.tzinfo is None else expiry
        if expiry <= _dt.now(UTC):
            return "authorization_expired"
    live_recipient = fp.model_fingerprint(live_target)
    if live_recipient != job.target_fingerprint:
        return "recipient_changed"
    # Recompute the authorization fingerprint from the frozen, verified manifest.
    snapshot = (job.target_snapshot or {}).get("target_refs") or []
    recomputed = fp.authorization_fingerprint(
        db_owner, target_refs=snapshot, purpose=job.purpose, budget=job.budget,
        level=job.level, token_id=job.token_id, recipient=live_recipient,
        pipeline_version=job.pipeline_version or PIPELINE_VERSION,
        prompt_version=job.prompt_version or PROMPT_VERSION,
        schema_version=job.schema_version or SCHEMA_VERSION,
        deletion_epoch=job.deletion_epoch,
    )
    if recomputed != job.authorization_fingerprint:
        return "authorization_changed"
    return None


def _job_view(job: IntelligenceJob) -> dict:
    return {
        "id": job.id,
        "fingerprint": job.authorization_fingerprint,
        "level": job.level,
        "execution_state": job.execution_state,
        "review_state": job.review_state,
        "billing_state": job.billing_state,
        "budget": job.budget,
        "recipient": job.target_fingerprint,
        "created_at": job.created_at.isoformat(),
    }


async def job_view(db: AsyncSession, owner: str, job_id: str) -> dict:
    job = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.id == job_id, IntelligenceJob.user_id == owner
        )
    )
    if job is None:
        raise LookupError("找不到分析任务")
    return _job_view(job)


async def job_control(
    db: AsyncSession, owner: str, job_id: str, action: str
) -> dict:
    """Pause, resume, cancel or re-authorise a job, with a revision fence."""
    await check_write_scope(db, owner)
    job = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.id == job_id, IntelligenceJob.user_id == owner
        )
    )
    if job is None:
        raise LookupError("找不到分析任务")
    transitions = {
        "pause": {"queued", "running"},
        "resume": {"paused"},
        "cancel": {"queued", "running", "paused"},
        "reauthorize": {"expired", "authorization_changed", "needs_reauthorize", "paused"},
    }
    if action not in transitions or job.execution_state not in transitions[action]:
        raise AnalysisError("该状态不允许此操作")
    if action == "pause":
        job.execution_state = "paused"
    elif action == "resume":
        job.execution_state = "queued"
        job.authorization_expiry = _now() + JOB_TTL
    elif action == "cancel":
        job.execution_state = "cancelled"
        await db.execute(
            __import__("sqlalchemy").update(IntelligenceUnit)
            .where(IntelligenceUnit.job_id == job.id, IntelligenceUnit.status == "queued")
            .values(status="cancelled")
        )
    elif action == "reauthorize":
        job.execution_state = "queued"
        job.authorization_expiry = _now() + JOB_TTL
        job.revision += 1
    job.review_state = "none" if action in ("resume", "reauthorize") else job.review_state
    await db.flush()
    return _job_view(job)
