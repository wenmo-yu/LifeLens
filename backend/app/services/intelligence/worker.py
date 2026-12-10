"""M1.3 unified extraction worker.

Implements the transaction boundaries in the M1 spec §5.4:
short DB transaction to claim+reserve, external call WITHOUT a DB lock, then a
separate transaction that re-checks owner/write-scope/deletion/lease/grant before
publishing any finding. Lost lease, deletion or revoked authorisation produces no
body; fees are settled honestly and no failed call is retried automatically.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.provider import ModelUnavailable, json_messages
from app.models.intelligence_job import (
    IntelligenceAttempt,
    IntelligenceCoverage,
    IntelligenceJob,
    IntelligenceUnit,
)
from app.runtime.store import StaleInput, check_write_scope
from app.services import personal_decision_model as gateway
from app.services.intelligence import extraction, findings
from app.services.intelligence import source_refs as refs

LEASE_TTL = timedelta(minutes=3)
OPERATION = "personal.intelligence.extract"


class WorkerError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    """Normalise SQLite's naive datetimes for comparisons."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _fence(job: IntelligenceJob, unit: IntelligenceUnit) -> str:
    import hashlib
    return hashlib.sha256(
        f"{job.id}|{unit.id}|{unit.attempt_no}|{job.revision}|{job.deletion_epoch}".encode()
    ).hexdigest()


async def _claim(db: AsyncSession) -> dict | None:
    """Atomically claim one queued unit with a lease and reserved attempt."""
    unit = await db.scalar(
        select(IntelligenceUnit)
        .where(IntelligenceUnit.status == "queued")
        .order_by(IntelligenceUnit.created_at, IntelligenceUnit.id)
        .limit(1)
    )
    if unit is None:
        return None
    job = await db.get(IntelligenceJob, unit.job_id, populate_existing=True)
    if job is None or job.execution_state != "queued":
        return None
    if job.authorization_expiry and _aware(job.authorization_expiry) <= _now():
        unit.status = "expired"
        job.execution_state = "expired"
        await db.flush()
        return None
    # Budget authority is the attempt ledger: only in-flight holds + settled spend.
    spent = await db.scalar(
        select(func.coalesce(func.sum(IntelligenceAttempt.reserved_tokens), 0)).where(
            IntelligenceAttempt.job_id == job.id,
            IntelligenceAttempt.billing_state.in_(("held", "settled", "unknown")),
        )
    ) or 0
    reserve = unit.reserve_estimate
    if spent + reserve > job.budget:
        unit.status = "insufficient_budget"
        job.billing_state = "exhausted"
        await db.flush()
        return None

    # CAS queued -> leased inside this transaction.
    unit.attempt_no += 1
    unit.lease_id = str(uuid4())
    unit.lease_until = _now() + LEASE_TTL
    unit.fence = _fence(job, unit)
    unit.status = "leased"
    attempt = IntelligenceAttempt(
        id=str(uuid4()), job_id=job.id, unit_id=unit.id,
        attempt_no=unit.attempt_no, user_id=unit.user_id,
        lease_id=unit.lease_id, fence=unit.fence,
        payload_hash=unit.context_hash, target_fingerprint=job.target_fingerprint,
        reserved_tokens=reserve, billing_state="held", dispatch_state="queued",
        started_at=_now(),
    )
    db.add(attempt)
    await db.flush()
    target = gateway.model_target()
    if target is None:
        # Pre-dispatch failure: release the hold without any model call.
        unit.status = "queued"
        unit.lease_id = None
        unit.lease_until = None
        attempt.billing_state = "cancelled"
        attempt.dispatch_state = "cancelled"
        attempt.error_code = "model_unavailable"
        attempt.finished_at = _now()
        job.execution_state = "paused"
        await db.flush()
        return None
    payload_items = []
    for index, ref in enumerate(unit.target_refs):
        try:
            resolved = await refs.resolve(db, unit.user_id, ref)
            text = resolved["text"][resolved["span_start"]:resolved["span_end"]]
        except (refs.RefError, ValueError):
            text = _ref_text(ref)
        payload_items.append({
            "input_id": str(ref.get("input_id") or index),
            "text": text,
        })
    payload = json_messages(
        extraction.SYSTEM_PROMPT,
        json.dumps(payload_items, ensure_ascii=False),
        {
            "type": "object",
            "properties": {
                "candidates": {"type": "array"},
                "abstentions": {"type": "array"},
            },
        },
    )
    return {
        "unit_id": unit.id, "job_id": job.id, "attempt_id": attempt.id,
        "owner": unit.user_id, "fence": unit.fence, "lease": unit.lease_id,
        "target": target, "payload": payload, "refs": unit.target_refs,
        "level": job.level, "deletion_epoch": job.deletion_epoch,
        "coverage_key": unit.coverage_key,
    }


def _ref_text(ref: dict) -> str:
    return str(ref.get("quote") or ref.get("text") or ref.get("source_id") or "")


async def process_one(factory) -> bool:
    """Process at most one unit. Returns whether a unit was claimed."""
    try:
        async with factory.begin() as db:
            call = await _claim(db)
    except StaleInput:
        return False
    if call is None:
        return False

    output = None
    usage: dict = {}
    error: str | None = None
    uncertain = False
    try:
        result, usage = await gateway._provider(call["target"]).generate_json_with_usage(
            messages=call["payload"], operation=OPERATION,
            max_output_tokens=call["target"].max_output_tokens,
            max_response_bytes=gateway.MAX_RESPONSE_BYTES,
        )
        output = result
    except ModelUnavailable as exc:
        error = "模型没有返回可核对结果"
        uncertain = exc.reason in ("timeout", "connection_error")
    except Exception:  # structural / transport failures settle consumed fees
        error = "模型输出结构校验失败"

    try:
        async with factory.begin() as db:
            await _settle(db, call, output, usage, error, uncertain)
    except (StaleInput, WorkerError, LookupError):
        return False
    return True


async def _settle(
    db: AsyncSession, call: dict, output, usage: dict, error: str | None, uncertain: bool
) -> None:
    owner = call["owner"]
    unit = await db.get(IntelligenceUnit, call["unit_id"], populate_existing=True)
    job = await db.get(IntelligenceJob, call["job_id"], populate_existing=True)
    attempt = await db.get(IntelligenceAttempt, call["attempt_id"], populate_existing=True)
    if unit is None or job is None or attempt is None:
        return
    # Fence: a paused/cancelled/re-authorised job or deleted owner must not publish.
    try:
        await check_write_scope(
            db, owner,
            expected_deletion=call["deletion_epoch"],
        )
    except StaleInput:
        error = "数据在分析期间发生变化"
    if (
        unit.lease_id != call["lease"] or unit.fence != call["fence"]
        or job.deletion_epoch != call["deletion_epoch"]
        or job.execution_state != "queued"
    ):
        error = error or "租约或授权已失效"

    incoming, outgoing = usage.get("input_tokens"), usage.get("output_tokens")
    if isinstance(incoming, int) and isinstance(outgoing, int) and min(incoming, outgoing) >= 0:
        attempt.actual_in, attempt.actual_out = incoming, outgoing
        attempt.billing_state = "settled"
    else:
        attempt.billing_state = "unknown"
    attempt.dispatch_state = "failed" if error else "completed"
    attempt.error_code = error[:80] if error else None
    attempt.finished_at = _now()

    published = 0
    if output is not None and not error:
        try:
            validated = await extraction.validate(
                db, owner, output, call["refs"], level=call["level"]
            )
            for candidate in validated.candidates:
                await findings.create(
                    db, owner,
                    refs=[candidate.ref], statement=candidate.statement,
                    category=candidate.category, modality=candidate.modality,
                    quality_state="experimental" if call["level"] == "L1" else "validated",
                    job_id=call["job_id"], unit_id=call["unit_id"],
                    attempt_id=call["attempt_id"],
                )
                published += 1
        except (extraction.ExtractionError, findings.FindingError, ValueError):
            error = "模型输出存在非法引句或来源，已拒绝整个片段"

    # Coverage is only successful for a fully validated, settled unit.
    coverage_state = "stale" if error else "success"
    existing = await db.scalar(
        select(IntelligenceCoverage).where(
            IntelligenceCoverage.user_id == owner,
            IntelligenceCoverage.coverage_key == call["coverage_key"],
        )
    )
    if existing is None:
        db.add(IntelligenceCoverage(
            id=str(uuid4()), user_id=owner, coverage_key=call["coverage_key"],
            state=coverage_state, latest_attempt_id=call["attempt_id"],
            unit_fingerprint=unit.context_hash, candidate_count=published,
            updated_at=_now(),
        ))
    elif error:
        db.execute(
            update(IntelligenceCoverage)
            .where(IntelligenceCoverage.id == existing.id)
            .values(state="stale", updated_at=_now())
        )

    unit.status = "unknown" if uncertain else "failed" if error else "completed"
    unit.lease_id, unit.lease_until = None, None
    job.execution_state = "paused" if uncertain else "completed" if not error else "completed"
    await db.flush()
