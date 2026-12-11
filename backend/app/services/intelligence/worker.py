"""M1.3 unified extraction worker.

Implements the transaction boundaries in the M1 spec §5.4:
short DB transaction to claim+reserve, external call WITHOUT a DB lock, then a
separate transaction that re-checks owner/write-scope/deletion/lease/grant before
publishing any finding. Lost lease, deletion or revoked authorisation produces no
body; fees are settled honestly and no failed call is retried automatically.
"""

from __future__ import annotations

import hashlib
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
from app.services.intelligence import analysis, extraction, findings
from app.services.intelligence import source_refs as refs

LEASE_TTL = timedelta(minutes=3)
OPERATION = "personal.intelligence.extract"
TERMINAL_UNIT = {"completed", "failed", "unknown", "expired", "cancelled", "insufficient_budget"}


class WorkerError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    """Normalise SQLite's naive datetimes for comparisons."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _fence(job: IntelligenceJob, unit: IntelligenceUnit) -> str:
    return hashlib.sha256(
        f"{job.id}|{unit.id}|{unit.attempt_no}|{job.revision}|{job.deletion_epoch}".encode()
    ).hexdigest()


async def _recover_leases(db: AsyncSession) -> int:
    """Recover stale leases without turning a sent request into a free retry.

    A request that was actually dispatched has an unknown outcome: its hold is
    settled as ``unknown`` and the unit becomes terminal. Only an unsent claim
    may be returned to the queue.
    """
    now = _now()
    stale = await db.scalars(
        select(IntelligenceUnit).where(
            IntelligenceUnit.status == "leased",
            IntelligenceUnit.lease_until.is_not(None),
            IntelligenceUnit.lease_until < now,
        )
    )
    count = 0
    for unit in stale.all():
        attempts = (await db.scalars(
            select(IntelligenceAttempt).where(
                IntelligenceAttempt.unit_id == unit.id,
                IntelligenceAttempt.attempt_no == unit.attempt_no,
                IntelligenceAttempt.billing_state == "held",
            )
        )).all()
        sent = any(item.dispatch_state == "sent" for item in attempts)
        for attempt in attempts:
            attempt.billing_state = "unknown" if sent else "cancelled"
            attempt.dispatch_state = "unknown_result" if sent else "expired"
            attempt.error_code = "lease_expired_unknown" if sent else "lease_expired"
            attempt.finished_at = now
        unit.status = "unknown" if sent else "queued"
        unit.lease_id, unit.lease_until = None, None
        count += 1
    if count:
        await db.flush()
    return count


async def _expire_jobs(db: AsyncSession) -> int:
    """Move expired authorisations out of the dispatchable queue."""
    now = _now()
    expired = (await db.scalars(
        select(IntelligenceJob).where(
            IntelligenceJob.execution_state.in_(("queued", "running")),
            IntelligenceJob.authorization_expiry.is_not(None),
            IntelligenceJob.authorization_expiry <= now,
        )
    )).all()
    for job in expired:
        job.execution_state = "expired"
        await db.execute(
            update(IntelligenceUnit)
            .where(IntelligenceUnit.job_id == job.id, IntelligenceUnit.status == "queued")
            .values(status="expired")
        )
    if expired:
        await db.flush()
    return len(expired)


async def _claim(db: AsyncSession) -> dict | None:
    """Claim one queued unit via conditional UPDATE (real CAS), then verify authority.

    Two workers racing for the same unit cannot both win: the UPDATE only matches
    rows still in ``queued`` state and the rowcount is authoritative.
    """
    await _recover_leases(db)
    await _expire_jobs(db)
    # The queue contains units of many jobs. A non-executable job must never
    # block later jobs, so only units with a dispatchable parent are selected.
    unit = await db.scalar(
        select(IntelligenceUnit)
        .join(IntelligenceJob, IntelligenceJob.id == IntelligenceUnit.job_id)
        .where(
            IntelligenceUnit.status == "queued",
            IntelligenceJob.execution_state.in_(("queued", "running")),
            IntelligenceJob.level.in_(analysis.DISPATCHABLE_LEVELS),
        )
        .order_by(IntelligenceUnit.created_at, IntelligenceUnit.job_id, IntelligenceUnit.position)
        .limit(1)
    )
    if unit is None:
        return None
    job = await db.get(IntelligenceJob, unit.job_id, populate_existing=True)
    if job is None or job.execution_state not in ("queued", "running"):
        return None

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

    lease = str(uuid4())
    attempt_no = unit.attempt_no + 1
    # Fence is computed from the *next* attempt number and persisted atomically
    # with the CAS so both workers and the settle path see the same value.
    fence = hashlib.sha256(
        f"{job.id}|{unit.id}|{attempt_no}|{job.revision}|{job.deletion_epoch}".encode()
    ).hexdigest()
    claim_no = await db.scalar(
        update(IntelligenceUnit)
        .where(IntelligenceUnit.id == unit.id, IntelligenceUnit.status == "queued")
        .values(
            status="leased", attempt_no=attempt_no, lease_id=lease,
            lease_until=_now() + LEASE_TTL, fence=fence,
        )
        .returning(IntelligenceUnit.attempt_no)
    )
    if claim_no is None:
        await db.rollback()
        return None

    # Refresh in-memory copy so later fence/stale checks read persisted values.
    await db.refresh(unit)
    attempt = IntelligenceAttempt(
        id=str(uuid4()), job_id=job.id, unit_id=unit.id,
        attempt_no=attempt_no, user_id=unit.user_id,
        lease_id=lease, fence=fence,
        payload_hash=unit.context_hash, target_fingerprint=job.target_fingerprint,
        reserved_tokens=reserve, billing_state="held", dispatch_state="queued",
        started_at=_now(),
    )
    db.add(attempt)
    job.execution_state = "running"
    await db.flush()

    # Re-verify the complete send authority BEFORE any network call. Changed
    # model/recipient/budget/scope/expiry/token/sources must abort dispatch,
    # not merely block the write after data has already left the device.
    live_target = gateway.model_target()
    verdict = await analysis.verify_dispatch_live(db, unit.user_id, job, live_target)
    if verdict is not None:
        unit.status = "cancelled" if verdict == "l0_manual_only" else "needs_reauthorize"
        unit.lease_id, unit.lease_until = None, None
        attempt.billing_state, attempt.dispatch_state = "cancelled", "cancelled"
        attempt.error_code, attempt.finished_at = verdict, _now()
        if verdict != "l0_manual_only":
            job.execution_state = "needs_reauthorize"
        await db.flush()
        return None

    # Fail closed if any authorised span can no longer be resolved; never fall
    # back to cached/approximate text for an outbound model call.
    payload_items = []
    try:
        for index, ref in enumerate(unit.target_refs):
            resolved = await refs.resolve(db, unit.user_id, ref)
            text = resolved["text"][resolved["span_start"]:resolved["span_end"]]
            input_id = str(ref.get("input_id") or index)
            payload_items.append({
                "input_id": input_id,
                # ``id`` is the legacy producer's alias; it addresses the same
                # authorised input and grants no additional scope.
                "id": input_id,
                "text": text,
            })
    except (refs.RefError, ValueError, KeyError, TypeError):
        unit.status = "expired"
        unit.lease_id, unit.lease_until = None, None
        attempt.billing_state, attempt.dispatch_state = "cancelled", "cancelled"
        attempt.error_code, attempt.finished_at = "source_unavailable", _now()
        await db.flush()
        return None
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
    # Dispatch receipt: from here on the call is "sent" and its outcome is
    # unknown until settle. Lease recovery must not retry it as an unsent claim.
    attempt.dispatch_state = "sent"
    attempt.finished_at = None
    await db.flush()
    return {
        "unit_id": unit.id, "job_id": job.id, "attempt_id": attempt.id,
        "owner": unit.user_id, "fence": fence, "lease": lease,
        "job_revision": job.revision,
        "target": live_target, "payload": payload, "refs": unit.target_refs,
        "level": job.level, "deletion_epoch": job.deletion_epoch,
        "coverage_key": unit.coverage_key,
    }


async def process_one(factory) -> bool:
    """Process at most one unit. Returns whether a unit was claimed."""
    try:
        async with factory.begin() as db:
            call = await _claim(db)
    except StaleInput:
        return False
    if call is None:
        return False

    async def before_dispatch() -> None:
        """Re-check send authority in a fresh transaction, immediately before egress."""
        async with factory.begin() as db:
            current = await db.get(IntelligenceJob, call["job_id"], populate_existing=True)
            if current is None:
                raise StaleInput("job_missing")
            verdict = await analysis.verify_dispatch_live(
                db, call["owner"], current, call["target"]
            )
            if verdict is not None:
                raise StaleInput(verdict)

    output = None
    usage: dict = {}
    error: str | None = None
    uncertain = False
    try:
        result, usage = await gateway._provider(call["target"]).generate_json_with_usage(
            messages=call["payload"], operation=OPERATION,
            max_output_tokens=call["target"].max_output_tokens,
            max_response_bytes=gateway.MAX_RESPONSE_BYTES,
            before_dispatch=before_dispatch,
        )
        output = result
    except StaleInput:
        # Authority changed before egress: release the unsent hold without a retry.
        async with factory.begin() as db:
            attempt = await db.get(IntelligenceAttempt, call["attempt_id"], populate_existing=True)
            if attempt is not None and attempt.billing_state == "held":
                attempt.billing_state, attempt.dispatch_state = "cancelled", "cancelled"
                attempt.error_code, attempt.finished_at = "authorization_revoked", _now()
        return False
    except ModelUnavailable as exc:
        error = "模型没有返回可核对结果"
        uncertain = exc.reason in ("timeout", "connection_error")
    except Exception:  # structural / transport failures settle consumed fees
        error = "模型输出结构校验失败"

    try:
        async with factory.begin() as db:
            return await _settle(db, call, output, usage, error, uncertain)
    except (StaleInput, WorkerError, LookupError):
        return False


def _aggregate_job_state(units: list[IntelligenceUnit]) -> str:
    """Derive the parent state from ALL units; never from a single settlement.

    A unit failing (or being uncertain) must not abort siblings that are still
    executable, and must not mark the whole job terminal while others remain.
    """
    statuses = {unit.status for unit in units}
    if "leased" in statuses or "queued" in statuses:
        return "running"
    if "paused" in statuses:
        return "paused"
    if "needs_reauthorize" in statuses:
        return "needs_reauthorize"
    if statuses and statuses <= {"completed", "covered"}:
        return "completed"
    if statuses and statuses <= {"cancelled"}:
        return "cancelled"
    if statuses and statuses <= {"expired"}:
        return "expired"
    if statuses and statuses <= {"not_processed_budget"}:
        return "partial_failed"
    if statuses and statuses.issubset(
        {
            "completed", "covered", "failed", "unknown",
            "insufficient_budget", "not_processed_budget",
        }
    ):
        return "completed_with_exceptions"
    return "completed"


async def _settle(
    db: AsyncSession, call: dict, output, usage: dict, error: str | None, uncertain: bool
) -> bool:
    owner = call["owner"]
    unit = await db.get(IntelligenceUnit, call["unit_id"], populate_existing=True)
    job = await db.get(IntelligenceJob, call["job_id"], populate_existing=True)
    attempt = await db.get(IntelligenceAttempt, call["attempt_id"], populate_existing=True)
    if unit is None or job is None or attempt is None:
        return False

    # A replaced lease, pause, cancel, re-authorisation or deletion must never
    # let a late result publish. The fence is derived from the *current* job
    # revision, so a re-authorised job always rejects the old attempt.
    stale = (
        unit.lease_id != call["lease"] or unit.fence != call["fence"]
        or job.deletion_epoch != call["deletion_epoch"]
        or job.revision != call["job_revision"]
        or job.execution_state != "running"
        or attempt.dispatch_state != "sent"
    )
    try:
        await check_write_scope(db, owner, expected_deletion=call["deletion_epoch"])
    except StaleInput:
        stale = True
    if stale:
        # The call was already sent: its fee is unknown, never silently freed.
        attempt.billing_state = "unknown"
        attempt.dispatch_state = "stale"
        attempt.error_code = "fence_rejected"
        attempt.finished_at = _now()
        await db.flush()
        return False

    incoming, outgoing = usage.get("input_tokens"), usage.get("output_tokens")
    if isinstance(incoming, int) and isinstance(outgoing, int) and min(incoming, outgoing) >= 0:
        attempt.actual_in, attempt.actual_out = incoming, outgoing
        # The budget ledger records what was actually consumed, not the reserve.
        attempt.reserved_tokens = incoming + outgoing
        attempt.billing_state = "settled"
    else:
        attempt.billing_state = "unknown"
    attempt.dispatch_state = "failed" if error else "completed"
    attempt.error_code = error[:80] if error else None
    attempt.finished_at = _now()

    # Validate the entire unit first. Any illegal candidate rejects the whole
    # unit; only after full validation succeeds are findings written, in the
    # same transaction as the attempt/coverage receipts.
    published = 0
    validated = None
    if output is not None and not error:
        try:
            validated = await extraction.validate(
                db, owner, output, call["refs"], level=call["level"]
            )
        except (extraction.ExtractionError, ValueError, KeyError, TypeError):
            source_gone = False
            for ref in call["refs"]:
                try:
                    await refs.resolve(db, owner, ref)
                except (refs.RefError, ValueError, KeyError, TypeError):
                    source_gone = True
                    break
            error = "source_unavailable" if source_gone else "模型输出存在非法引句，已拒绝整个片段"
    if validated is not None and not error:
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

    if published:
        job.review_state = "pending"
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

    unit.status = (
        "cancelled" if error == "source_unavailable"
        else "unknown" if uncertain else "failed" if error else "completed"
    )
    unit.lease_id, unit.lease_until = None, None
    siblings = await db.scalars(
        select(IntelligenceUnit).where(IntelligenceUnit.job_id == job.id)
    )
    job.execution_state = _aggregate_job_state(siblings.all())
    # Budget is settled over the whole Job: unknown results stay conservative.
    ledger = await db.scalar(
        select(func.coalesce(func.sum(IntelligenceAttempt.reserved_tokens), 0)).where(
            IntelligenceAttempt.job_id == job.id,
            IntelligenceAttempt.billing_state.in_(("held", "settled", "unknown")),
        )
    ) or 0
    job.billing_state = "exhausted" if ledger >= job.budget else "available"
    await db.flush()
    # A rejected unit stops the drain loop for this tick; the next scheduler
    # tick continues with the remaining executable units.
    return error != "source_unavailable"
