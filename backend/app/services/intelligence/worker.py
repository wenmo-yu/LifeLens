"""M1.3 unified extraction worker.

Implements the transaction boundaries in the M1 spec §5.4:
short DB transaction to claim+reserve, external call WITHOUT a DB lock, then a
separate transaction that re-checks owner/write-scope/deletion/lease/grant before
publishing any finding. Lost lease, deletion or revoked authorisation produces no
body; fees are settled honestly and no failed call is retried automatically.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.provider import ModelUnavailable
from app.models.intelligence_job import (
    IntelligenceAttempt,
    IntelligenceCoverage,
    IntelligenceJob,
    IntelligenceUnit,
)
from app.runtime.store import StaleInput, check_write_scope
from app.services import personal_decision_model as gateway
from app.services.intelligence import (
    analysis,
    extraction,
    findings,
    operations,
    outbound,
    synthesis,
)
from app.services.intelligence import source_refs as refs

LEASE_TTL = timedelta(minutes=3)
OPERATION = "personal.intelligence.extract"
TERMINAL_UNIT = {"completed", "failed", "unknown", "expired", "cancelled", "insufficient_budget"}


class WorkerError(ValueError):
    pass


def _missing_contract(job: IntelligenceJob, unit: IntelligenceUnit) -> bool:
    """F7: true when the unit/authorisation predates the frozen outbound contract.

    A unit is dispatchable only with BOTH digests, real input/output ceilings,
    the conservative reserve ceiling, and a fully declared job authorisation
    (fingerprint, policy/prompt/schema/pipeline versions, expiry). Anything
    less is a legacy authorisation: it may be shown as history, but must be
    re-authorised instead of replayed.
    """
    return (
        not unit.outbound_digest
        or not unit.evidence_digest
        or unit.input_upper_bound is None
        or unit.output_upper_bound is None
        or unit.reserve_upper_bound is None
        or not job.authorization_fingerprint
        or not job.policy
        or not job.prompt_version
        or not job.schema_version
        or not job.pipeline_version
        or job.authorization_expiry is None
    )


def _render_spec(job: IntelligenceJob) -> tuple[str, dict]:
    """Prompt/schema for this job's operation handler (B1 / D1 shared spec)."""
    handler = operations.spec(job.operation or operations.EXTRACT_OPERATION)
    return handler.system_prompt, handler.schema


def _frozen_meta(job: IntelligenceJob, unit: IntelligenceUnit) -> dict:
    """The exact contract fields frozen at authorisation, used to re-render.

    Re-rendering with these values (not recomputed ones) proves live text is
    still the bytes the user authorised; a unit without them predates the full
    grant and must be re-authorised rather than dispatched (D1 fail closed).
    """
    handler = operations.spec(job.operation or operations.EXTRACT_OPERATION)
    return {
        "operation": handler.name,
        "prompt_version": handler.prompt_version,
        "schema_version": handler.schema_version,
        "pipeline_version": handler.pipeline_version,
        "recipient": job.target_fingerprint,
        "input_upper_bound": unit.input_upper_bound,
        "output_upper_bound": unit.output_upper_bound,
    }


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
    job_ids: set[str] = set()
    for unit in stale.all():
        job_ids.add(unit.job_id)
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
        # Recovered units must not leave a parent stuck in "running" forever.
        for job_id in job_ids:
            job = await db.get(IntelligenceJob, job_id, populate_existing=True)
            if job is not None and job.execution_state in ("queued", "running"):
                await _refresh_job_state(db, job)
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


async def _close_unit(
    db: AsyncSession,
    job: IntelligenceJob,
    unit: IntelligenceUnit | None,
    *,
    attempt: IntelligenceAttempt | None,
    status: str,
    reason: str,
    billing_state: str = "cancelled",
    dispatch_state: str = "cancelled",
) -> None:
    """One terminal transition for pre-dispatch refusals (D4).

    Only the lease this attempt owns is cleared; a newer lease is never touched.
    The attempt's fee state and the unit's status therefore cannot diverge.
    """
    if unit is not None:
        owns_lease = attempt is None or unit.lease_id in (None, attempt.lease_id)
        if owns_lease:
            unit.status = status
            unit.lease_id, unit.lease_until = None, None
    if attempt is not None:
        attempt.billing_state = billing_state
        attempt.dispatch_state = dispatch_state
        attempt.error_code = reason[:80]
        attempt.finished_at = _now()
    await db.flush()


async def _refresh_job_state(db: AsyncSession, job: IntelligenceJob) -> None:
    """Aggregate the parent from the current authorisation's units only."""
    siblings = await db.scalars(
        select(IntelligenceUnit).where(
            IntelligenceUnit.job_id == job.id,
            IntelligenceUnit.authorized_revision == job.revision,
        )
    )
    job.execution_state = _aggregate_job_state(list(siblings.all()))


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
            # B3: only units bound to the job's current authorisation revision
            # may dispatch; a stale unit from a re-authorised manifest is dead.
            IntelligenceUnit.authorized_revision == IntelligenceJob.revision,
            IntelligenceJob.execution_state.in_(("queued", "running")),
            IntelligenceJob.level.in_(analysis.DISPATCHABLE_LEVELS),
        )
        .order_by(IntelligenceUnit.created_at, IntelligenceUnit.job_id, IntelligenceUnit.position)
        .limit(1)
    )
    if unit is None:
        return None
    # Lock the parent row before computing the budget headroom: two workers
    # claiming units of the same job must serialise, or both can reserve past
    # the job budget based on the same stale sum.
    job = await db.scalar(
        select(IntelligenceJob)
        .where(IntelligenceJob.id == unit.job_id)
        .with_for_update()
    )
    if job is None or job.execution_state not in ("queued", "running"):
        return None
    if unit.authorized_revision != job.revision:
        return None

    spent = await db.scalar(
        select(func.coalesce(func.sum(IntelligenceAttempt.reserved_tokens), 0)).where(
            IntelligenceAttempt.job_id == job.id,
            IntelligenceAttempt.billing_state.in_(("held", "settled", "unknown")),
        )
    ) or 0
    # D1/F7 fail closed: a unit with no frozen outbound contract predates the
    # full grant and must be re-authorised, never dispatched on the old manifest.
    if _missing_contract(job, unit):
        await _close_unit(
            db, job, unit, attempt=None, status="needs_reauthorize",
            reason="missing_outbound_contract",
        )
        job.execution_state = "needs_reauthorize"
        await db.flush()
        return None
    input_upper = int(unit.input_upper_bound or 0)
    granted_output = int(unit.output_upper_bound or 0)
    # Real ceiling: never above the grant, the model cap or what the job has
    # left after reserving this unit's input upper bound (D3).
    output_ceiling = min(granted_output, job.budget - spent - input_upper)
    reserve = input_upper + max(0, output_ceiling)
    if output_ceiling < analysis.MIN_OUTPUT_TOKENS or spent + reserve > job.budget:
        job.billing_state = "exhausted"
        await _close_unit(
            db, job, unit, attempt=None, status="insufficient_budget",
            reason="insufficient_budget",
        )
        await _refresh_job_state(db, job)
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
        # payload_hash is the real outbound contract digest, filled in after the
        # frozen render below; the coverage key lives on the unit (D1/K16).
        payload_hash="", target_fingerprint=job.target_fingerprint,
        reserved_tokens=reserve,
        reserved_upper_bound=unit.reserve_upper_bound or reserve,
        billing_state="held", dispatch_state="queued",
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
        await _close_unit(
            db, job, unit, attempt=attempt,
            status="cancelled" if verdict == "l0_manual_only" else "needs_reauthorize",
            reason=verdict,
        )
        if verdict != "l0_manual_only":
            job.execution_state = "needs_reauthorize"
        await db.flush()
        return None

    # Fail closed if any authorised span can no longer be resolved; never fall
    # back to cached/approximate text for an outbound model call.
    payload_items = []
    try:
        for index, ref in enumerate(unit.target_refs):
            # Outbound model context may never consume a retained historical
            # version; a corrected source aborts dispatch (A3).
            resolved = await refs.resolve(db, unit.user_id, ref, require_current=True)
            text = resolved["text"][resolved["span_start"]:resolved["span_end"]]
            input_id = str(ref.get("input_id") or index)
            # Keep every typed ref field: the shared renderer binds role,
            # span and source identity into both digests and the wire payload.
            payload_items.append({
                **ref,
                "input_id": input_id,
                # ``id`` is the legacy producer's alias; it addresses the same
                # authorised input and grants no additional scope.
                "id": input_id,
                "role": ref.get("role") or "support",
                "text": text,
            })
    except (refs.RefError, ValueError, KeyError, TypeError):
        await _close_unit(
            db, job, unit, attempt=attempt, status="expired",
            reason="source_unavailable",
        )
        await _refresh_job_state(db, job)
        await db.flush()
        return None
    # B2/D1: one renderer produces the frozen outbound payload using the SAME
    # operation spec and frozen contract values as the preview. Both digests are
    # reproduced; either mismatch aborts before any provider call.
    handler = operations.spec(job.operation or operations.EXTRACT_OPERATION)
    meta = _frozen_meta(job, unit)
    rendered = outbound.render(handler.system_prompt, payload_items, schema=handler.schema, **meta)
    authorised_digest = unit.outbound_digest
    if authorised_digest != rendered.outbound_digest:
        await _close_unit(
            db, job, unit, attempt=attempt, status="expired",
            reason="payload_changed_after_authorization",
        )
        await _refresh_job_state(db, job)
        await db.flush()
        return None
    attempt.payload_hash = rendered.outbound_digest
    payload = rendered.messages
    # Dispatch receipt: from here on the call is "sent" and its outcome is
    # unknown until settle. Lease recovery must not retry it as an unsent claim.
    attempt.dispatch_state = "sent"
    attempt.finished_at = None
    await db.flush()
    return {
        "unit_id": unit.id, "job_id": job.id, "attempt_id": attempt.id,
        "owner": unit.user_id, "fence": fence, "lease": lease,
        "job_revision": job.revision, "unit_revision": unit.authorized_revision,
        "unit_refs": unit.target_refs,
        "target": live_target, "payload": payload, "refs": unit.target_refs,
        "level": job.level, "deletion_epoch": job.deletion_epoch,
        "coverage_key": unit.coverage_key, "operation": job.operation,
        "payload_digest": rendered.outbound_digest,
        "evidence_digest": rendered.evidence_digest,
        "redaction_map": rendered.redaction_map,
        "shown_by_id": {item["input_id"]: item["text"] for item in rendered.items},
        # Hard output ceiling granted to this attempt (D3).
        "max_output_tokens": output_ceiling,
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
        """Re-check send authority and the frozen payload immediately before egress."""
        async with factory.begin() as db:
            current = await db.get(IntelligenceJob, call["job_id"], populate_existing=True)
            if current is None:
                raise StaleInput("job_missing")
            verdict = await analysis.verify_dispatch_live(
                db, call["owner"], current, call["target"]
            )
            if verdict is not None:
                raise StaleInput(verdict)
            # B3: the unit must still belong to this authorisation revision and
            # its refs must be a subset of the job's frozen target set.
            live_unit = await db.get(IntelligenceUnit, call["unit_id"])
            frozen_refs = (current.target_snapshot or {}).get("target_refs") or []
            frozen_keys = {
                (r.get("kind"), r.get("source_id"), r.get("source_version"),
                 r.get("span_start"), r.get("span_end"))
                for r in frozen_refs
            }
            if (
                live_unit is None
                or live_unit.authorized_revision != current.revision
                or live_unit.lease_id != call["lease"]
                or any(
                    (r.get("kind"), r.get("source_id"), r.get("source_version"),
                     r.get("span_start"), r.get("span_end")) not in frozen_keys
                    for r in call["unit_refs"]
                )
            ):
                raise StaleInput("unit_revision_or_refs_changed")
            # B2: re-resolve and re-render the exact authorised text under the
            # current gate; if bytes differ from the frozen digest, do not send.
            live_items = []
            try:
                for index, ref in enumerate(call["refs"]):
                    resolved = await refs.resolve(db, call["owner"], ref, require_current=True)
                    live_items.append({
                        **ref,
                        "input_id": str(ref.get("input_id") or index),
                        "role": ref.get("role") or "support",
                        "text": resolved["text"][resolved["span_start"]:resolved["span_end"]],
                    })
            except (refs.RefError, ValueError, KeyError, TypeError) as exc:
                raise StaleInput("source_unavailable_before_dispatch") from exc
            prompt, schema = _render_spec(current)
            meta = _frozen_meta(current, live_unit)
            live_rendered = outbound.render(prompt, live_items, schema=schema, **meta)
            if (
                live_rendered.outbound_digest != call["payload_digest"]
                or live_rendered.evidence_digest != call["evidence_digest"]
            ):
                raise StaleInput("payload_changed_before_dispatch")

    output = None
    usage: dict = {}
    error: str | None = None
    uncertain = False
    try:
        result, usage = await gateway._provider(call["target"]).generate_json_with_usage(
            messages=call["payload"], operation=OPERATION,
            # Never exceed the granted output ceiling, even if the model allows
            # more; the reserve is a real upper bound (D3).
            max_output_tokens=min(
                call["max_output_tokens"], call["target"].max_output_tokens
            ),
            max_response_bytes=gateway.MAX_RESPONSE_BYTES,
            before_dispatch=before_dispatch,
        )
        output = result
    except StaleInput:
        # before_dispatch runs before the HTTP call: nothing actually left the
        # device, so release the hold as cancelled (never charge an unsent call).
        async with factory.begin() as db:
            attempt = await db.get(IntelligenceAttempt, call["attempt_id"], populate_existing=True)
            unit = await db.get(IntelligenceUnit, call["unit_id"], populate_existing=True)
            job = await db.get(IntelligenceJob, call["job_id"], populate_existing=True)
            if attempt is not None:
                attempt.billing_state, attempt.dispatch_state = "cancelled", "cancelled"
                attempt.error_code, attempt.finished_at = "authorization_revoked", _now()
            if unit is not None and unit.lease_id == call["lease"]:
                unit.status = "needs_reauthorize"
                unit.lease_id, unit.lease_until = None, None
            if job is not None:
                await _refresh_job_state(db, job)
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
    if not statuses:
        return "failed"
    if "leased" in statuses or "queued" in statuses:
        return "running"
    if "paused" in statuses:
        return "paused"
    if "needs_reauthorize" in statuses:
        return "needs_reauthorize"
    if statuses <= {"completed", "covered"}:
        return "completed"
    if statuses <= {"cancelled"}:
        return "cancelled"
    if statuses <= {"expired"}:
        return "expired"
    if statuses <= {"failed"}:
        return "failed"
    if statuses <= {"not_processed_budget"}:
        return "partial_failed"
    if statuses <= {
        "completed", "covered", "failed", "unknown",
        "insufficient_budget", "not_processed_budget",
    }:
        return "completed_with_exceptions"
    # Exhaustive fallback: an unrecognised mix is a partial failure, never a
    # silent "completed" (D4). A new state must be classified explicitly.
    return "partial_failed"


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
        or unit.authorized_revision != job.revision
        or job.execution_state != "running"
        or attempt.dispatch_state != "sent"
    )
    try:
        await check_write_scope(db, owner, expected_deletion=call["deletion_epoch"])
    except StaleInput:
        stale = True
    if stale:
        # The call was already sent: a late response still settles whatever
        # usage the provider reported, but can never publish its result.
        incoming, outgoing = usage.get("input_tokens"), usage.get("output_tokens")
        if isinstance(incoming, int) and isinstance(outgoing, int) and min(incoming, outgoing) >= 0:
            attempt.actual_in, attempt.actual_out = incoming, outgoing
            attempt.reserved_tokens = incoming + outgoing
            attempt.billing_state = "settled"
        else:
            attempt.billing_state = "unknown"
        attempt.dispatch_state = "stale"
        attempt.error_code = "fence_rejected"
        attempt.finished_at = _now()
        if unit.lease_id == call["lease"]:
            unit.lease_id, unit.lease_until = None, None
        await db.flush()
        await _refresh_job_state(db, job)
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
    if output is not None and not error and call.get("operation") == "synthesis":
        # B1: synthesis operation validates against its frozen manifest subset
        # and stores only model-adopted evidence, never the whole snapshot.
        try:
            result = await synthesis.publish_from_job(db, owner, job, unit, output)
            published = 1 if result.get("status") == "created" else 0
        except (synthesis.SynthesisError, ValueError, KeyError, TypeError) as exc:
            error = f"综合输出未通过校验：{str(exc)[:60]}"
    elif output is not None and not error:
        try:
            validated = await extraction.validate(
                db, owner, output, call["refs"], level=call["level"],
                redaction_map=call.get("redaction_map"),
                shown_by_id=call.get("shown_by_id"),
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
        await db.execute(
            update(IntelligenceCoverage)
            .where(IntelligenceCoverage.id == existing.id)
            .values(state="stale", latest_attempt_id=call["attempt_id"], updated_at=_now())
        )
    else:
        # A successful retry of a previously stale coverage must restore it;
        # otherwise the segment stays permanently marked stale.
        await db.execute(
            update(IntelligenceCoverage)
            .where(IntelligenceCoverage.id == existing.id)
            .values(
                state="success", latest_attempt_id=call["attempt_id"],
                unit_fingerprint=unit.context_hash, candidate_count=published,
                updated_at=_now(),
            )
        )

    unit.status = (
        "cancelled" if error == "source_unavailable"
        else "unknown" if uncertain else "failed" if error else "completed"
    )
    unit.lease_id, unit.lease_until = None, None
    siblings = await db.scalars(
        select(IntelligenceUnit).where(
            IntelligenceUnit.job_id == job.id,
            # A re-authorisation supersedes the old unit set; those terminal
            # rows must not decide the state of the current authorisation.
            IntelligenceUnit.authorized_revision == job.revision,
        )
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
