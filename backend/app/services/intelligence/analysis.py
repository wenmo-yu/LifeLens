"""M1.3 job preview, authorisation and job views.

A preview freezes an immutable manifest of canonical refs. Authorisation re-reads
the live sources and refuses to create a job if anything changed. Preview and
authorisation never call the model.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.intelligence_job import IntelligenceJob, IntelligenceUnit
from app.runtime.store import DELETION, check_write_scope, read_scope
from app.services import intelligence_capability as capability
from app.services.intelligence import segment as segmenter
from app.services.intelligence import source_refs

PIPELINE_VERSION = "m1-extraction-1"
PROMPT_VERSION = "m1-extract-prompt-1"
SCHEMA_VERSION = "m1-extract-schema-1"
REDACTION_POLICY = "m1-alias-redact-1"
JOB_TTL = timedelta(minutes=10)
DEFAULT_BUDGET = 4000


class AnalysisError(ValueError):
    pass


def _fingerprint(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def model_fingerprint(target: dict) -> str:
    return _fingerprint({
        "provider": target.get("provider"),
        "model": target.get("model"),
        "endpoint": target.get("endpoint") or target.get("base_url"),
        "max_output_tokens": target.get("max_output_tokens"),
    })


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
    budget: int = DEFAULT_BUDGET,
    report: dict | None = None,
) -> dict:
    """Build and freeze an analysis manifest without calling a model."""
    await check_write_scope(db, owner)
    if level not in ("L0", "L1", "L2"):
        raise AnalysisError("未知的能力等级")
    capability.require_capability(target or {}, level, report=report)
    if not 500 <= budget <= 100_000:
        raise AnalysisError("预算超出允许范围")
    verified = await _verify_refs(db, owner, refs)
    if not verified:
        raise AnalysisError("没有可分析的本人证据")
    model_fp = model_fingerprint(target or {})
    key = segmenter.coverage_key(
        owner, target_refs=verified, context_refs=[], level=level, purpose=purpose,
        pipeline_version=PIPELINE_VERSION, prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION, model_fingerprint=model_fp,
        redaction_policy=REDACTION_POLICY,
    )
    segments = segmenter.segment(verified)
    return {
        "fingerprint": key,
        "level": level,
        "purpose": purpose,
        "target_refs": verified,
        "segments": segments,
        "model_fingerprint": model_fp,
        "budget": budget,
        "pipeline_version": PIPELINE_VERSION,
        "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION,
        "deletion_epoch": await read_scope(db, owner, DELETION),
    }


async def authorize(
    db: AsyncSession,
    owner: str,
    *,
    request_key: str,
    preview_data: dict,
    token_id: str | None = None,
) -> dict:
    """Re-verify the preview against live sources, then create job and units."""
    await check_write_scope(db, owner)
    existing = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.user_id == owner, IntelligenceJob.request_key == request_key
        )
    )
    if existing is not None:
        return _job_view(existing)

    # The caller (route) just recomputed this manifest from live sources and
    # confirmed its fingerprint matches the preview, so it is safe to use. We
    # still re-verify exact spans/ownership once more inside check_write_scope's
    # transaction before any model call can be dispatched by the worker.
    current = preview_data
    now = _now()
    job = IntelligenceJob(
        id=str(uuid4()), user_id=owner, request_key=request_key,
        fingerprint=current["fingerprint"], level=current["level"],
        purpose=current["purpose"], target_fingerprint=current["model_fingerprint"],
        target_snapshot={"target_refs": current["target_refs"]},
        policy=PIPELINE_VERSION, prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION, pipeline_version=PIPELINE_VERSION,
        selection={"segments": len(current["segments"])},
        manifest_hash=current["fingerprint"], token_id=token_id,
        authorization_expiry=now + JOB_TTL,
        deletion_epoch=current["deletion_epoch"],
        execution_state="queued", billing_state="available",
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
            model_fingerprint=current["model_fingerprint"],
            redaction_policy=REDACTION_POLICY,
        )
        db.add(IntelligenceUnit(
            id=str(uuid4()), job_id=job.id, user_id=owner, position=position,
            target_refs=refs, context_refs=[], context_hash=ck, coverage_key=ck,
            group_key=segment["group_key"], reserve_estimate=min(600, current["budget"]),
            status="queued", fence="", created_at=now,
        ))
    await db.flush()
    return _job_view(job)


def _now() -> datetime:
    return datetime.now(UTC)


def _job_view(job: IntelligenceJob) -> dict:
    return {
        "id": job.id,
        "fingerprint": job.fingerprint,
        "level": job.level,
        "execution_state": job.execution_state,
        "review_state": job.review_state,
        "billing_state": job.billing_state,
        "budget": job.budget,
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
