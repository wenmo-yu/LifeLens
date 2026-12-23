"""M1.3 job preview, authorisation and pre-dispatch re-verification.

The three fingerprints are deliberately distinct (see ``fingerprints``):
coverage answers "processed?", authorization answers "may we still send this to
that recipient for this budget?", and the attempt fence answers "may this late
result still write?". Preview and authorisation never call the model.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.intelligence_job import (
    IntelligenceAttempt,
    IntelligenceCoverage,
    IntelligenceJob,
    IntelligenceUnit,
)
from app.runtime.store import DELETION, check_write_scope, read_scope
from app.security.auth import load_run_token
from app.services import intelligence_capability as capability
from app.services.intelligence import fingerprints as fp
from app.services.intelligence import operations, source_refs, tokens
from app.services.intelligence import segment as segmenter

PIPELINE_VERSION = "m1-extraction-3"
PROMPT_VERSION = "m1-extract-prompt-3"
SCHEMA_VERSION = "m1-extract-schema-3"
REDACTION_POLICY = "m1-alias-redact-1"
JOB_TTL = timedelta(minutes=10)
DEFAULT_BUDGET = 4000
# A unit whose remaining budget cannot grant this much output is not dispatched:
# a call with an effectively zero output ceiling cannot produce a useful result.
MIN_OUTPUT_TOKENS = 64
# L0 is manual-only: selecting exact source spans and confirming by the user.
# It never dispatches to an external model.
# L3 synthesis jobs are dispatchable only through the shared worker, and still
# gated by a matching L3 capability report in verify_dispatch_live (fail-closed).
DISPATCHABLE_LEVELS = {"L1", "L2", "L3"}


class AnalysisError(ValueError):
    pass


class ReauthorizeRequired(AnalysisError):
    """The job must be re-previewed and explicitly confirmed before resuming."""


def _now() -> datetime:
    return datetime.now(UTC)


async def _covered_keys(db: AsyncSession, owner: str, keys: list[str]) -> set[str]:
    """Coverage is a real incremental gate, not just a stored hash.

    Only a successful, source-validated coverage receipt excludes a unit. Stale
    or failed coverage never suppresses re-analysis.
    """
    if not keys:
        return set()
    rows = await db.scalars(
        select(IntelligenceCoverage.coverage_key).where(
            IntelligenceCoverage.user_id == owner,
            IntelligenceCoverage.coverage_key.in_(keys),
            IntelligenceCoverage.state == "success",
        )
    )
    return set(rows.all())


async def _verify_refs(
    db, owner: str, refs: list[dict], *, purpose: str = "self", recipient: str | None = None,
) -> list[dict]:
    """Resolve exact spans AND pass the single evidence read gate (K21)."""
    from app.services import personal_evidence_policy as policy

    verified = []
    for ref in refs:
        if ref.get("subject") != "self":
            raise AnalysisError("只有本人证据可以进入分析")
        resolved = await source_refs.resolve(db, owner, ref)
        gate = await policy.gate_model_evidence(
            db, owner, resolved, action="model_context",
            purpose=purpose, recipient=recipient,
        )
        if not gate.get("allowed"):
            raise AnalysisError(
                "证据不符合模型使用授权：" + str(gate.get("reason_code") or "not_allowed")
            )
        verified.append({
            "input_id": str(ref.get("input_id") or len(verified)),
            "origin_hint": ref.get("origin_hint"),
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
    max_refs: int = 12,
    mode: str = "incremental",
) -> dict:
    """Build a frozen, fully-bound manifest. No model call is made here."""
    await check_write_scope(db, owner)
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner, persist=False)
    except migration_service.OwnerMigrationRequired as exc:
        raise AnalysisError(str(exc)) from exc
    if level not in ("L0", "L1", "L2"):
        raise AnalysisError("未知的能力等级")
    if mode not in ("quick", "incremental", "full"):
        raise AnalysisError("未知的分析模式")
    capability.require_capability(target or {}, level, report=report)
    if not 500 <= budget <= 100_000:
        raise AnalysisError("预算超出允许范围")
    recipient = fp.model_fingerprint(target)
    verified = await _verify_refs(
        db, owner, refs, purpose=purpose, recipient=recipient,
    )
    if not verified:
        raise AnalysisError("没有可分析的本人证据")
    deletion_epoch = await read_scope(db, owner, DELETION)
    # Coverage key: material + model + policy, WITHOUT budget/authorization.
    coverage = segmenter.coverage_key(
        owner, target_refs=verified, context_refs=[], level=level, purpose=purpose,
        pipeline_version=PIPELINE_VERSION, prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION, model_fingerprint=recipient,
        redaction_policy=REDACTION_POLICY, mode=mode,
    )
    # Freeze the exact redacted outbound payload. The whole-set digest describes
    # the user-visible evidence view; each Unit additionally binds the complete
    # execution contract below (D1).
    from app.services.intelligence import outbound

    spec = operations.spec(operations.operation_for_level(level))
    model_max = int((target or {}).get("max_output_tokens") or 600)
    prompt_overhead = tokens.estimate_text_tokens(
        spec.system_prompt
    ) + tokens.estimate_text_tokens(json.dumps(spec.schema, ensure_ascii=False, sort_keys=True))

    span_text: dict[str, str] = {}
    for ref in verified:
        resolved = await source_refs.resolve(db, owner, ref, require_current=True)
        span_text[ref["input_id"]] = resolved["text"][
            resolved["span_start"]:resolved["span_end"]
        ]
    whole_view = outbound.render(
        spec.system_prompt,
        outbound.build_render_items([
            {**ref, "text": span_text[ref["input_id"]]} for ref in verified
        ]),
        schema=spec.schema,
        redaction_policy=outbound.REDACTION_POLICY,
    )
    payload_digest_value = whole_view.evidence_digest
    segments = segmenter.segment(verified, max_refs=max_refs)
    segment_keys = [
        segmenter.coverage_key(
            owner, target_refs=segment["refs"], context_refs=[], level=level,
            purpose=purpose, pipeline_version=PIPELINE_VERSION,
            prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION,
            model_fingerprint=recipient, redaction_policy=REDACTION_POLICY, mode=mode,
        )
        for segment in segments
    ]
    covered = await _covered_keys(db, owner, segment_keys)
    # Freeze each segment's evidence view and its real budget ceiling before
    # selection, so the budget decides on the actual outbound size instead of a
    # fixed 150-600 guess (D3).
    prepared: list[dict] = []
    for segment in segments:
        items = outbound.build_render_items([
            {
                **ref,
                "input_id": str(ref.get("input_id") or ""),
                "text": span_text.get(str(ref.get("input_id") or ""), ""),
            }
            for ref in segment["refs"]
        ])
        input_upper = prompt_overhead + sum(
            tokens.estimate_text_tokens(item["text"]) for item in items
        ) + tokens.MESSAGE_OVERHEAD * len(items)
        prepared.append({"items": items, "input_upper": input_upper})
    selected_keys: set[str] = set()
    eligible: list[str] = []
    omitted: list[dict] = []
    spent = 0
    # Balanced selection: first give every distinct source one executable
    # segment, then spend the remaining budget in stable source/time order.
    order = sorted(
        range(len(segments)),
        key=lambda index: (
            0 if segments[index]["group_key"] not in {
                segment["group_key"] for segment in segments[:index]
            } else 1,
            index,
        ),
    )
    if mode == "quick":
        order = sorted(range(len(segments)), key=lambda index: index)
    for index in order:
        segment, key = segments[index], segment_keys[index]
        view = prepared[index]
        segment["coverage_key"] = key
        segment["excluded"] = key in covered and mode == "incremental"
        segment["status"] = "covered" if segment["excluded"] else "eligible"
        segment["reason"] = "already_covered" if segment["excluded"] else None
        if segment["excluded"]:
            continue
        eligible.append(key)
        # Output is capped by the model, the unit's remaining budget and never
        # silently zero: an impossible ceiling is reported, not clamped.
        budget_remaining = budget - spent - view["input_upper"]
        out_upper = tokens.output_upper_bound(
            model_max=model_max, budget_remaining=budget_remaining,
        )
        reserve = view["input_upper"] + out_upper
        view["reserve"] = reserve
        view["output_upper"] = out_upper
        segment["reserve_estimate"] = reserve
        if out_upper >= MIN_OUTPUT_TOKENS and spent + reserve <= budget:
            selected_keys.add(key)
            spent += reserve
            segment["status"] = "selected"
        else:
            segment["status"] = "not_processed_budget"
            segment["reason"] = (
                "output_ceiling_too_small" if out_upper < MIN_OUTPUT_TOKENS
                else "budget_exhausted"
            )
            omitted.append({
                "coverage_key": key, "group_key": segment["group_key"],
                "reason": segment["reason"], "reserve_estimate": reserve,
            })
    selected = [key for key in segment_keys if key in selected_keys]
    # Per-Unit frozen digests: ``evidence_digest`` is the masked view the user
    # reviews; ``outbound_digest`` binds the complete execution contract (the
    # prompt, schema, versions, recipient and budget ceiling). Both are in
    # stable segment order so position identifies the Unit unambiguously.
    unit_digests: list[str] = []
    for index, segment in enumerate(segments):
        view = prepared[index]
        output_upper = view.get("output_upper", 0)
        if output_upper == 0:
            output_upper = tokens.output_upper_bound(
                model_max=model_max, budget_remaining=max(0, budget - view["input_upper"]),
            )
        rendered_unit = outbound.render(
            spec.system_prompt, view["items"], schema=spec.schema,
            redaction_policy=outbound.REDACTION_POLICY,
            operation=spec.name, prompt_version=spec.prompt_version,
            schema_version=spec.schema_version, pipeline_version=spec.pipeline_version,
            recipient=recipient, input_upper_bound=view["input_upper"],
            output_upper_bound=output_upper,
        )
        view["reserve"] = view["input_upper"] + output_upper
        view["output_upper"] = output_upper
        segment["shown"] = rendered_unit.items
        segment["evidence_digest"] = rendered_unit.evidence_digest
        segment["outbound_digest"] = rendered_unit.outbound_digest
        segment["input_upper_bound"] = view["input_upper"]
        segment["output_upper_bound"] = output_upper
        segment["reserve_upper_bound"] = view["reserve"]
        segment["reserve_estimate"] = view["reserve"]
        segment["payload_digest"] = rendered_unit.outbound_digest
        unit_digests.append(rendered_unit.outbound_digest)
    # Authorization fingerprint: the complete send authority. It binds the
    # recipient, budget, exact source set AND every Unit's outbound digest.
    auth_fp = fp.authorization_fingerprint(
        owner, target_refs=verified, purpose=purpose, budget=budget, level=level,
        token_id=token_id, recipient=recipient, pipeline_version=PIPELINE_VERSION,
        prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION,
        deletion_epoch=deletion_epoch, mode=mode,
        unit_digests=unit_digests,
    )
    # The authorisation binds the complete verified source set, not the current
    # coverage selection. Replaying an old preview after coverage changed must
    # still produce the same fingerprint (the resulting job marks covered units).
    return {
        "fingerprint": auth_fp,
        "authorization_fingerprint": auth_fp,
        "payload_digest": payload_digest_value,
        "unit_digests": unit_digests,
        "coverage_key": coverage,
        "level": level,
        "purpose": purpose,
        "mode": mode,
        "target_refs": verified,
        "segments": segments,
        "eligible": eligible,
        "selected": selected,
        "omitted": omitted,
        "excluded": sorted(covered),
        "reserve_estimate": spent,
        "recipient": recipient,
        "operation": spec.name,
        "expires_in_seconds": int(JOB_TTL.total_seconds()),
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
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner)
    except migration_service.OwnerMigrationRequired as exc:
        raise AnalysisError(str(exc)) from exc
    existing = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.user_id == owner, IntelligenceJob.request_key == request_key
        )
    )
    if existing is not None:
        # K28: the same request_key may only replay the SAME authorisation.
        # Reusing it for a different manifest must not return the old job.
        if (
            existing.authorization_fingerprint
            != preview_data.get("authorization_fingerprint")
            or existing.level != preview_data.get("level")
            or existing.purpose != preview_data.get("purpose")
            or existing.budget != preview_data.get("budget")
        ):
            raise AnalysisError("该请求键已用于不同的分析授权，请使用新的请求键")
        return _job_view(existing)
    current = preview_data
    now = _now()
    job = IntelligenceJob(
        id=str(uuid4()), user_id=owner, request_key=request_key,
        fingerprint=current["authorization_fingerprint"],
        authorization_fingerprint=current["authorization_fingerprint"],
        level=current["level"],
        purpose=current["purpose"], target_fingerprint=current["recipient"],
        # Bind every Unit's exact outbound digest into the frozen snapshot so
        # dispatch can verify the same bytes the user authorised (L1/L2 now
        # share L3's content-level contract).
        target_snapshot={
            "target_refs": current["target_refs"],
            "unit_digests": current.get("unit_digests") or [],
        },
        policy=PIPELINE_VERSION, prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION, pipeline_version=PIPELINE_VERSION,
        selection={
            "segments": len(current["segments"]),
            "mode": current["mode"],
            "coverage": current["coverage_key"],
            "excluded": current.get("excluded", []),
            "eligible": current.get("eligible", []),
            "selected": current.get("selected", []),
            "omitted": current.get("omitted", []),
        },
        manifest_hash=current["coverage_key"], token_id=token_id or current.get("token_id"),
        authorization_expiry=now + JOB_TTL,
        deletion_epoch=current["deletion_epoch"],
        execution_state="queued" if current["dispatchable"] else "manual_only",
        billing_state="available",
        revision=1, budget=current["budget"], created_at=now,
    )
    db.add(job)
    await db.flush()
    await _create_units(db, owner, job, current, now, revision=1)
    result = _job_view(job)
    result["excluded"] = current.get("excluded", [])
    return result


async def _create_units(
    db: AsyncSession, owner: str, job: IntelligenceJob, current: dict,
    now, *, revision: int,
) -> None:
    """Create one immutable unit set bound to an authorisation revision (B3)."""
    for position, segment in enumerate(current["segments"]):
        refs = segment["refs"]
        ck = segmenter.coverage_key(
            owner, target_refs=refs, context_refs=[], level=current["level"],
            purpose=current["purpose"], pipeline_version=PIPELINE_VERSION,
            prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION,
            model_fingerprint=current["recipient"],
            redaction_policy=REDACTION_POLICY, mode=current["mode"],
        )
        db.add(IntelligenceUnit(
            id=str(uuid4()), job_id=job.id, user_id=owner, position=position,
            authorized_revision=revision,
            target_refs=refs, context_refs=[], context_hash=ck, coverage_key=ck,
            group_key=segment["group_key"],
            reserve_estimate=segment.get("reserve_estimate", 0),
            # Frozen at authorisation; dispatch may never exceed this ceiling.
            reserve_upper_bound=segment.get("reserve_upper_bound"),
            evidence_digest=segment.get("evidence_digest"),
            outbound_digest=segment.get("outbound_digest"),
            input_upper_bound=segment.get("input_upper_bound"),
            output_upper_bound=segment.get("output_upper_bound"),
            # Only selected, executable segments may be dispatched. Covered and
            # budget-omitted segments keep explicit terminal states for the UI.
            status=(
                "covered" if segment.get("status") == "covered" else
                "not_processed_budget" if segment.get("status") == "not_processed_budget" else
                ("queued" if current["dispatchable"] else "manual_only")
            ),
            fence="", created_at=now,
        ))
    await db.flush()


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
        mode=(job.selection or {}).get("mode", "incremental"),
        payload_digest=(job.target_snapshot or {}).get("payload_digest"),
        unit_digests=(job.target_snapshot or {}).get("unit_digests") or None,
    )
    if recomputed != job.authorization_fingerprint:
        return "authorization_changed"
    return None


async def verify_dispatch_live(
    db: AsyncSession,
    owner: str,
    job: IntelligenceJob,
    live_target: dict | None,
) -> str | None:
    """Re-read the *current* authority state immediately before dispatch.

    ``verify_dispatch`` checks the frozen manifest; this additionally checks
    that the issuing token is still usable, the account has not bumped its
    deletion epoch, the capability gate still passes, and every authorised
    source still resolves to the same version/identity/span.
    """
    verdict = verify_dispatch(owner, job, live_target)
    if verdict is not None:
        return verdict
    from app.services import personal_evidence_policy as policy
    from app.services.intelligence import migration as migration_service

    if live_target is None:
        return "model_unavailable"
    state = await migration_service.owner_migration_status(db, owner, persist=False)
    if not state["ready"]:
        return "owner_migration_required"
    try:
        capability.require_capability(live_target, job.level)
    except capability.CapabilityError as exc:
        return f"capability_{(str(exc)[:40])}"
    if job.token_id:
        token = await load_run_token(db, job.token_id, owner)
        if token is None or not {"write", "manage"}.intersection(token.scopes):
            return "authorization_token_revoked"
    if await read_scope(db, owner, DELETION) != job.deletion_epoch:
        return "account_changed"
    live_recipient = fp.model_fingerprint(live_target)
    for ref in (job.target_snapshot or {}).get("target_refs") or []:
        try:
            resolved = await source_refs.resolve(db, owner, ref)
        except (source_refs.RefError, ValueError, KeyError, TypeError):
            return "source_unavailable"
        if (
            resolved["source_version"] != ref.get("source_version")
            or resolved.get("identity_revision") != ref.get("identity_revision")
            or resolved["span_hash"] != ref.get("span_hash")
            or resolved["span_start"] != ref.get("span_start")
            or resolved["span_end"] != ref.get("span_end")
        ):
            return "source_changed"
        # K21: the same unified evidence read gate as every other consumer,
        # evaluated against the live target and the job's stated purpose.
        gate = await policy.gate_model_evidence(
            db, owner, resolved, action="model_context",
            purpose=job.purpose, recipient=live_recipient,
        )
        if not gate.get("allowed"):
            code = str(gate.get("reason_code") or "not_allowed")
            return f"evidence_{code}"
    return None


# Identity of the material itself. Other ref metadata is re-resolved by
# preview() and still bound by the echoed fingerprint, so it cannot be silently
# changed without being rejected; optional fields may be absent on the wire.
_REAUTHORIZE_SCOPE_KEYS = (
    "kind", "source_id", "source_version", "span_start", "span_end", "span_hash",
)


def _scope_signature(refs: list[dict]) -> list[tuple[str, str]]:
    """Exact identity of a frozen source set, independent of dict ordering."""
    return sorted(
        tuple((key, str(ref.get(key))) for key in _REAUTHORIZE_SCOPE_KEYS)
        for ref in refs
    )


async def _remaining_job_budget(db: AsyncSession, job: IntelligenceJob) -> int:
    spent = await db.scalar(
        select(func.coalesce(func.sum(IntelligenceAttempt.reserved_tokens), 0)).where(
            IntelligenceAttempt.job_id == job.id,
            IntelligenceAttempt.billing_state.in_(("held", "settled", "unknown")),
        )
    ) or 0
    return max(0, int(job.budget) - int(spent))


async def preview_reauthorize(
    db: AsyncSession,
    owner: str,
    job_id: str,
    *,
    target: dict | None = None,
    token_id: str | None = None,
) -> dict:
    """Preview a re-authorisation from the target job's own frozen scope.

    R02: a re-authorisation must never silently adopt the caller's current
    selection, model or budget. The only legal input is the job's frozen
    manifest, and the ceiling is the budget that is actually still unspent.
    """
    await check_write_scope(db, owner)
    job = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.id == job_id, IntelligenceJob.user_id == owner
        )
    )
    if job is None:
        raise LookupError("找不到分析任务")
    if job.operation == "synthesis":
        raise AnalysisError("综合任务请使用综合预览，不走提取任务重新授权")
    if job.execution_state not in ("expired", "needs_reauthorize", "paused", "cancelled"):
        raise AnalysisError("该状态不允许重新授权")
    refs = list((job.target_snapshot or {}).get("target_refs") or [])
    if not refs:
        raise AnalysisError("原任务缺少冻结来源，无法重新预览")
    remaining = await _remaining_job_budget(db, job)
    if remaining < 500:
        raise AnalysisError("原任务剩余预算不足，请新建授权")
    result = await preview(
        db, owner, refs=refs, level=job.level, purpose=job.purpose,
        mode=(job.selection or {}).get("mode", "incremental"),
        budget=remaining, target=target, token_id=token_id,
    )
    result["job_id"] = job.id
    result["revision"] = job.revision
    result["scope"] = {
        "refs": refs, "level": job.level, "purpose": job.purpose,
        "mode": (job.selection or {}).get("mode", "incremental"),
        "budget": remaining, "original_budget": job.budget,
    }
    return result


async def reauthorize_job(
    db: AsyncSession,
    owner: str,
    job_id: str,
    *,
    request_key: str,
    fingerprint: str,
    refs: list[dict],
    level: str,
    purpose: str,
    budget: int,
    target: dict | None,
    token_id: str | None = None,
    mode: str = "incremental",
) -> dict:
    """Re-preview and explicitly confirm a changed authority before resuming.

    Never extends the original authorisation in place: a new preview is
    recomputed against live sources and recipient, the caller must echo its
    fingerprint, and the job revision advances so every in-flight fence is
    invalidated.
    """
    await check_write_scope(db, owner)
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner)
    except migration_service.OwnerMigrationRequired as exc:
        raise AnalysisError(str(exc)) from exc
    job = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.id == job_id, IntelligenceJob.user_id == owner
        )
    )
    if job is None:
        raise LookupError("找不到分析任务")
    if job.execution_state not in ("expired", "needs_reauthorize", "paused", "cancelled"):
        raise AnalysisError("该状态不允许重新授权")
    if job.operation != "synthesis":
        # R02: a re-authorisation may only re-confirm the job's own scope and
        # its still-unspent budget. A changed selection is a new authorisation.
        frozen = list((job.target_snapshot or {}).get("target_refs") or [])
        if _scope_signature(refs) != _scope_signature(frozen):
            raise AnalysisError("重新授权只能沿用原任务范围；范围变化请新建授权")
        remaining = await _remaining_job_budget(db, job)
        if budget > remaining:
            raise AnalysisError("重新授权预算不得超过原任务剩余预算")
    # Different operations have different input preparation and output
    # validation. The execution infrastructure is shared, but an L3 synthesis
    # job must never be re-authorised through the L0-L2 extraction preview.
    if job.operation == "synthesis":
        from app.services.intelligence import synthesis as synthesis_service

        result = await synthesis_service.reauthorize_job(
            db, owner, job, target=target, fingerprint=fingerprint,
            budget=budget, token_id=token_id,
        )
        return result
    if mode == "synthesis":
        raise AnalysisError("只有综合任务可以使用 synthesis 模式")
    current = await preview(
        db, owner, refs=refs, level=level, purpose=purpose,
        target=target, budget=budget, mode=mode, token_id=token_id,
    )
    if current["fingerprint"] != fingerprint:
        raise ReauthorizeRequired("资料、接收方或预算已变化，请重新预览并确认")
    now = _now()
    # Bind the actual authorising token: dispatch re-verifies the fingerprint
    # with job.token_id, so a parent token may never authorise a different run.
    job.token_id = token_id
    job.authorization_fingerprint = current["authorization_fingerprint"]
    job.fingerprint = current["authorization_fingerprint"]
    job.target_fingerprint = current["recipient"]
    job.target_snapshot = {
        "target_refs": current["target_refs"],
        "unit_digests": current.get("unit_digests") or [],
    }
    job.selection = {
        **(job.selection or {}),
        "mode": current["mode"],
        "coverage": current["coverage_key"],
        "excluded": current.get("excluded", []),
        "eligible": current.get("eligible", []),
        "selected": current.get("selected", []),
        "omitted": current.get("omitted", []),
    }
    job.purpose = current["purpose"]
    job.level = current["level"]
    job.budget = current["budget"]
    job.deletion_epoch = current["deletion_epoch"]
    job.authorization_expiry = now + JOB_TTL
    job.execution_state = "queued"
    job.revision += 1
    job.review_state = "none"
    job.billing_state = "available"
    # B3: never reuse an old unit's target_refs under a new authorisation. Void
    # every not-yet-settled unit of the old revision, then create a fresh frozen
    # unit set from the new preview. Settled/completed units keep their history
    # and cost receipts untouched.
    await db.execute(
        update(IntelligenceUnit)
        .where(
            IntelligenceUnit.job_id == job.id,
            IntelligenceUnit.authorized_revision < job.revision,
            IntelligenceUnit.status.in_((
                "queued", "paused", "expired", "needs_reauthorize", "leased",
            )),
        )
        .values(status="superseded", lease_id=None, lease_until=None, fence="")
    )
    await _create_units(db, owner, job, current, now, revision=job.revision)
    await db.flush()
    result = _job_view(job)
    result["excluded"] = current.get("excluded", [])
    return result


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
        "revision": job.revision,
        "excluded": (job.selection or {}).get("excluded", []),
        "authorization_expiry": (
            job.authorization_expiry.isoformat() if job.authorization_expiry else None
        ),
        "created_at": job.created_at.isoformat(),
    }


async def list_jobs(db: AsyncSession, owner: str, limit: int = 100, offset: int = 0) -> list[dict]:
    """Owner-scoped M1 analysis job history, newest first."""
    rows = await db.scalars(
        select(IntelligenceJob)
        .where(IntelligenceJob.user_id == owner)
        .order_by(IntelligenceJob.created_at.desc(), IntelligenceJob.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [_job_view(job) for job in rows]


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
    if action == "retry":
        # One retry authority for the canonical API and the legacy facade.
        return await job_retry(db, owner, job_id)
    if action not in transitions or job.execution_state not in transitions[action]:
        raise AnalysisError("该状态不允许此操作")
    if action in ("resume", "reauthorize", "retry"):
        from app.services.intelligence import migration as migration_service

        try:
            await migration_service.require_owner_ready(db, owner)
        except migration_service.OwnerMigrationRequired as exc:
            raise AnalysisError(str(exc)) from exc
    if action == "pause":
        job.execution_state = "paused"
        await db.execute(
            update(IntelligenceUnit)
            .where(IntelligenceUnit.job_id == job.id, IntelligenceUnit.status == "queued")
            .values(status="paused")
        )
    elif action == "resume":
        # Resuming an execution NEVER extends the original send authority. An
        # expired authorisation must go through reauthorize_job() instead.
        if job.authorization_expiry and _aware(job.authorization_expiry) <= _now():
            raise ReauthorizeRequired("原授权已过期，必须重新预览并确认")
        job.execution_state = "queued"
        await db.execute(
            update(IntelligenceUnit)
            .where(IntelligenceUnit.job_id == job.id, IntelligenceUnit.status == "paused")
            .values(status="queued")
        )
    elif action == "cancel":
        job.execution_state = "cancelled"
        await db.execute(
            update(IntelligenceUnit)
            .where(
                IntelligenceUnit.job_id == job.id,
                IntelligenceUnit.status.in_(("queued", "paused")),
            )
            .values(status="cancelled")
        )
    elif action == "retry":
        # Retry creates a new Attempt through the normal claim path; it never
        # extends the existing authorisation or restores stale success coverage.
        if job.authorization_expiry and _aware(job.authorization_expiry) <= _now():
            raise ReauthorizeRequired("原授权已过期，必须重新预览并确认")
        spent = await db.scalar(
            select(func.coalesce(func.sum(IntelligenceAttempt.reserved_tokens), 0)).where(
                IntelligenceAttempt.job_id == job.id,
                IntelligenceAttempt.billing_state.in_(("held", "settled", "unknown")),
            )
        ) or 0
        retryable = (await db.scalars(
            select(IntelligenceUnit).where(
                IntelligenceUnit.job_id == job.id,
                IntelligenceUnit.status.in_(("failed", "unknown")),
            ).order_by(IntelligenceUnit.position)
        )).all()
        if not retryable:
            raise AnalysisError("没有可重试的片段")
        needed = sum(
            min(600, max(150, 120 * len(unit.target_refs))) for unit in retryable
        )
        if spent + needed > job.budget:
            raise AnalysisError("剩余预算不足，请重新授权后再试")
        job.execution_state = "queued"
        job.review_state = "none"
        job.billing_state = "available"
        for unit in retryable:
            unit.status = "queued"
            unit.lease_id, unit.lease_until = None, None
    elif action == "reauthorize":
        raise ReauthorizeRequired("重新授权必须提交当前预览指纹，调用重新授权端点")
    job.review_state = "none" if action == "resume" else job.review_state
    await db.flush()
    return _job_view(job)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def job_units(db: AsyncSession, owner: str, job_id: str) -> list[dict]:
    """Unit-level view for legacy task queries and progress reporting."""
    job = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.id == job_id, IntelligenceJob.user_id == owner
        )
    )
    if job is None:
        raise LookupError("找不到分析任务")
    rows = await db.scalars(
        select(IntelligenceUnit)
        .where(IntelligenceUnit.job_id == job.id)
        .order_by(IntelligenceUnit.position)
    )
    return [{
        "id": unit.id, "position": unit.position, "status": unit.status,
        "attempt_no": unit.attempt_no, "coverage_key": unit.coverage_key,
        "target_count": len(unit.target_refs),
        "group_key": unit.group_key,
    } for unit in rows.all()]


async def job_ledger(db: AsyncSession, owner: str, job_id: str) -> dict:
    """Budget is settled across the entire Job, not an individual attempt."""
    job = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.id == job_id, IntelligenceJob.user_id == owner
        )
    )
    if job is None:
        raise LookupError("找不到分析任务")
    rows = await db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(IntelligenceAttempt.reserved_tokens), 0),
            func.coalesce(func.sum(IntelligenceAttempt.actual_in), 0),
            func.coalesce(func.sum(IntelligenceAttempt.actual_out), 0),
        ).where(IntelligenceAttempt.job_id == job.id)
    )
    count, reserved, actual_in, actual_out = rows.one()
    return {
        "budget": job.budget, "attempts": count, "reserved": int(reserved),
        "actual_in": int(actual_in), "actual_out": int(actual_out),
        "spent": int(actual_in or 0) + int(actual_out or 0),
    }


async def job_retry(db: AsyncSession, owner: str, job_id: str) -> dict:
    """Re-queue only units with a recoverable failure, under the current authority."""
    await check_write_scope(db, owner)
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner)
    except migration_service.OwnerMigrationRequired as exc:
        raise AnalysisError(str(exc)) from exc
    job = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.id == job_id, IntelligenceJob.user_id == owner
        )
    )
    if job is None:
        raise LookupError("找不到分析任务")
    if job.execution_state not in (
        "completed", "completed_with_exceptions", "paused", "failed", "partial_failed",
    ):
        raise AnalysisError("该状态不允许此操作")
    if job.authorization_expiry and _aware(job.authorization_expiry) <= _now():
        raise ReauthorizeRequired("原授权已过期，必须重新预览并确认")
    spent = await db.scalar(
        select(func.coalesce(func.sum(IntelligenceAttempt.reserved_tokens), 0)).where(
            IntelligenceAttempt.job_id == job.id,
            IntelligenceAttempt.billing_state.in_(("held", "settled", "unknown")),
        )
    ) or 0
    if spent >= job.budget:
        raise AnalysisError("预算已用尽，请重新授权")
    # A ``unknown`` attempt may already have produced a charged call; retrying it
    # silently would risk a duplicate fee. Only proven failures are re-queued,
    # and unknown work must go through explicit re-authorisation (D3/D4).
    result = await db.execute(
        update(IntelligenceUnit)
        .where(
            IntelligenceUnit.job_id == job.id,
            IntelligenceUnit.authorized_revision == job.revision,
            IntelligenceUnit.status.in_(("failed", "insufficient_budget")),
        )
        .values(status="queued", lease_id=None, lease_until=None, fence="")
    )
    if not result.rowcount:
        unknown = await db.scalar(
            select(func.count()).where(
                IntelligenceUnit.job_id == job.id,
                IntelligenceUnit.authorized_revision == job.revision,
                IntelligenceUnit.status == "unknown",
            )
        ) or 0
        if unknown:
            raise AnalysisError(
                "存在结果未知的片段，可能已产生费用；请重新预览并授权后再处理"
            )
        raise AnalysisError("没有可重试的片段")
    # A plain retry stays under the SAME authorisation: it creates new Attempts
    # for the failed units, not a new manifest. Advancing job.revision here
    # would strand the requeued units (worker only claims units whose
    # authorized_revision == job.revision). Only re-authorisation advances the
    # authorisation revision and builds a fresh unit set.
    job.execution_state = "queued"
    job.review_state = "none"
    await db.flush()
    return _job_view(job)
