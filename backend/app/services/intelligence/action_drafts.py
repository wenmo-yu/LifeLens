"""M3/J5: turn authorized advice into an editable draft, then an explicit plan.

Planning remains the only authority for capacity validation, activation and the
real-minute ledger. This module only freezes the evidence boundary, registers
exact dependencies, and refuses adoption when that boundary has changed.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_planning import PersonalGoal, PersonalPlan
from app.runtime.agent import personal_tools
from app.schemas.personal_planning import GoalInput, PlanActivate, PlanInput
from app.schemas.personal_profile import ClaimDraft
from app.services import personal_dependency as dependency
from app.services import personal_planning as planning
from app.services import personal_profile as profile

PIPELINE = "assistant-action-adoption-1"
# F6: marker written on new Advice so the maintenance migration can tell an
# already-contracted receipt from a pre-contract legacy row.
RECEIPT_CONTRACT = "f6-advice-receipt-v1"

# Operations that legitimately produce an Advice the user may adopt. A receipt
# from any other operation is not a suggestion and must not be trusted.
ADVICE_OPERATIONS = {
    "personal.decision_candidate", "personal.advice", "personal.synthesis",
    "agent_turn", "synthesis",
}
ADVISED_TASK_STATES = {"succeeded", "applied", "consumed", "completed"}


class ActionAdoptionError(ValueError):
    """Authorization, dependency or planning authority rejected the adoption."""


def action_text_digest(actions: list[dict], *, option: object | None = None) -> str:
    """Digest of the exact adopted action text, not a loose manifest subset.

    Only the fields the user sees as suggestion content are bound; action ids,
    audit metadata and mutable progress are deliberately excluded so a status
    write cannot change the proof.
    """
    canonical = {
        "option": str(option) if option is not None else None,
        "actions": [
            {
                "title": item.get("title"),
                "expected_outcome": item.get("expected_outcome"),
                "planned_minutes": item.get("planned_minutes"),
                "goal_ids": list(item.get("goal_ids") or []),
                "due_date": str(item.get("due_date")) if item.get("due_date") else None,
            }
            for item in actions
            if isinstance(item, dict)
        ],
    }
    raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _server_suggestion_revision(record, run_id: str | None) -> object | None:
    """The suggestion revision the server task actually produced, if recorded."""
    if run_id:
        result = record.result or {}
        return result.get("suggestion_revision") or result.get("revision")
    auth = record.authorization or {}
    saved = auth.get("saved_result") or {}
    if isinstance(saved, dict):
        revision = saved.get("suggestion_revision") or saved.get("revision")
        if revision is not None:
            return revision
    receipt = auth.get("generation_receipt")
    if isinstance(receipt, dict) and receipt.get("verified") is True:
        return receipt.get("suggestion_revision")
    return None


def _server_text_digest(record, run_id: str | None) -> str | None:
    """Digest the SERVER recorded for the exact suggestion text, if any."""
    sources: list[dict] = []
    if run_id:
        sources.append(record.result or {})
    else:
        auth = record.authorization or {}
        saved = auth.get("saved_result")
        if isinstance(saved, dict) and auth.get("result_digest"):
            from app.services.personal_model import _digest

            if auth["result_digest"] == _digest(saved):
                sources.append(saved)
        receipt = auth.get("generation_receipt")
        if isinstance(receipt, dict) and receipt.get("verified") is True:
            sources.append(receipt)
    for source in sources:
        for key in ("action_text_digest", "adopted_text_digest"):
            value = source.get(key)
            if isinstance(value, str) and len(value) == 64:
                return value
    return None


async def verify_generation_receipt(
    db: AsyncSession, owner: str, receipt: dict | None, *,
    manifest_fingerprint: str, manifest_refs: list[dict],
    adopted_actions: list[dict] | None = None, option: object | None = None,
) -> dict | None:
    """Validate a generation receipt against a SERVER-SIDE task record.

    The frontend may submit only an ID + adoption request; it must never be able
    to self-declare a trusted receipt. When absent, the advice is explicitly
    local-deterministic (no model inference is claimed).
    """
    if receipt is None:
        return None
    if not isinstance(receipt, dict) or not receipt:
        raise ActionAdoptionError("生成回执格式无效")

    from app.models.personal_planning import PersonalDecisionModelTask
    from app.models.run import AgentRun

    run_id = str(receipt.get("run_id") or "").strip()
    task_id = str(receipt.get("task_id") or "").strip()
    if not run_id and not task_id:
        raise ActionAdoptionError("生成回执缺少服务端任务标识")

    record = None
    record_fp = None
    if run_id:
        record = await db.get(AgentRun, run_id)
        if (
            record is None or record.user_id != owner
            or record.status != "succeeded"
            or record.operation not in ADVICE_OPERATIONS
        ):
            raise ActionAdoptionError("生成回执对应的任务不存在、未完成或不属于当前用户")
        payload = record.payload or {}
        result = record.result or {}
        record_fp = (
            payload.get("manifest_fingerprint") or result.get("manifest_fingerprint")
            or record.request_hash
        )
        generated_refs = result.get("evidence_refs") or result.get("adopted_evidence_refs")
    else:
        record = await db.scalar(
            select(PersonalDecisionModelTask).where(
                PersonalDecisionModelTask.id == task_id,
                PersonalDecisionModelTask.user_id == owner,
            )
        )
        if (
            record is None or record.status not in ADVISED_TASK_STATES
            or record.operation not in ADVICE_OPERATIONS
        ):
            raise ActionAdoptionError("生成回执对应的任务不存在、未完成或不属于当前用户")
        record_fp = (record.authorization or {}).get("fingerprint") or record.fingerprint
        auth = record.authorization or {}
        saved = auth.get("saved_result") or {}
        generated_refs = None
        if isinstance(saved, dict) and saved.get("evidence_refs") is not None:
            # F6: a saved result is only evidence when it still matches the
            # server-recorded digest; unverifiable legacy text cannot pass.
            from app.services.personal_model import _digest

            if auth.get("result_digest") == _digest(saved):
                generated_refs = saved.get("evidence_refs")
        if generated_refs is None:
            # F6: a task whose old result body was cleared can still prove its
            # generation through the server-normalized verified receipt.
            persisted = auth.get("generation_receipt")
            if (
                isinstance(persisted, dict)
                and persisted.get("verified") is True
                and persisted.get("source") == "server_task"
                and persisted.get("task_id") == record.id
                and persisted.get("operation") == record.operation
                and persisted.get("fingerprint") == record.fingerprint
                and isinstance(persisted.get("evidence_refs"), list)
            ):
                generated_refs = persisted["evidence_refs"]

    # K13: the receipt must bind THIS adoption's manifest, not just any manifest.
    # (1) it must match the caller's actual manifest_fingerprint; (2) it must
    # match the server task's recorded fingerprint. A client that omits the
    # fingerprint or points at a different run can no longer get model identity.
    supplied_fp = str(receipt.get("manifest_fingerprint") or "")
    if not supplied_fp:
        raise ActionAdoptionError("生成回执缺少选材指纹，不能作为模型建议")
    if supplied_fp != str(manifest_fingerprint):
        raise ActionAdoptionError("生成回执与本次采纳的选材不一致，请重新生成建议")
    if not record_fp:
        raise ActionAdoptionError("生成任务没有可核验的选材指纹，不能作为模型建议")
    if supplied_fp != str(record_fp):
        raise ActionAdoptionError("生成回执与生成任务的选材指纹不一致")

    # K13: a model receipt with no generated evidence cannot be proven - reject
    # rather than silently pass. A purely local deterministic draft carries no
    # receipt at all (handled by the None branch above).
    if generated_refs is None:
        raise ActionAdoptionError("生成任务未记录实际采用的证据，无法核验建议来源")
    adopted = {
        (str(r.get("kind")), str(r.get("source_id")), str(r.get("source_version")))
        for r in manifest_refs if isinstance(r, dict)
    }
    allowed = {
        (str(r.get("kind")), str(r.get("source_id")), str(r.get("source_version")))
        for r in generated_refs if isinstance(r, dict)
    }
    if adopted and not adopted <= allowed:
        raise ActionAdoptionError("采纳的资料与生成任务实际使用的证据不一致")

    # K13: the suggestion revision must be a real version the task produced,
    # not arbitrary client input. When the task records suggestions with a
    # revision, the receipt must match the latest produced revision.
    server_revision = _server_suggestion_revision(record, run_id)
    client_revision = receipt.get("suggestion_revision")
    if server_revision is not None and client_revision is not None:
        if str(client_revision) != str(server_revision):
            raise ActionAdoptionError("采纳的建议版本与生成任务不一致")
    if server_revision is None and client_revision is not None:
        # R12: a revision the server never produced is client invention.
        raise ActionAdoptionError("建议版本无法由服务端证明，不能作为模型建议")

    server_text = _server_text_digest(record, run_id)
    submitted_text = (
        action_text_digest(adopted_actions, option=option)
        if adopted_actions is not None else None
    )
    verified_text = bool(server_text and submitted_text and server_text == submitted_text)
    return {
        "run_id": run_id or None,
        "task_id": task_id or None,
        "operation": record.operation,
        "manifest_fingerprint": supplied_fp or None,
        "suggestion_revision": server_revision,
        "revision_verified": server_revision is not None,
        "server_text_digest": server_text,
        "adopted_text_digest": submitted_text,
        "text_verified": verified_text,
        # A user edit is legal, but must not be presented as the model's exact
        # wording. Absence of a server digest is likewise never proof.
        "user_edited": bool(server_text and submitted_text and not verified_text),
        "verified": True,
        "source": "server_task",
    }


async def create_draft(db: AsyncSession, owner: str, data) -> dict:
    """Create a plan draft from a manifest the user has just authorized."""
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner)
    except migration_service.OwnerMigrationRequired as exc:
        raise ActionAdoptionError(str(exc)) from exc
    selection = data.selection.model_dump(mode="json")
    frozen = await personal_tools.assert_current_manifest(
        db, owner, selection, data.manifest_fingerprint,
    )
    claims = []
    for identifier, revision in (selection.get("claim_versions") or {}).items():
        try:
            claims.extend(await profile.selected_claims(
                db, owner, [identifier], selection.get("purpose", "self"),
                {identifier: revision},
            ))
        except LookupError as exc:
            raise ActionAdoptionError(str(exc)) from exc
    plan = await planning.save_draft(db, owner, PlanInput(
        request_key=data.request_key, week_start=data.week_start,
        goal_ids=data.goal_ids, actions=data.actions, revisions=data.revisions,
    ))
    # K28: a replayed request_key must describe the SAME manifest; never
    # overwrite an existing draft's authority with a different selection.
    existing_plan = await db.get(PersonalPlan, plan.id, populate_existing=True)
    prior_advice = (existing_plan.input_revision_set or {}).get("advice") or {}
    if prior_advice and (
        prior_advice.get("manifest_fingerprint") != data.manifest_fingerprint
        or prior_advice.get("manifest") != frozen["manifest"]
    ):
        raise ActionAdoptionError("本次请求已用于其他授权上下文，请使用新的请求键")
    # D3: register dependencies for EVERY input in the frozen manifest, not only
    # claims. A goal/decision/career/ledger input that later changes must also
    # put this draft into needs-review and block new activation.
    stored = existing_plan
    # K01: bind to the draft's stable evidence version (not a literal "1"),
    # so inherited/replayed rows keep matching their authority.
    plan_version = str(
        ((stored.input_revision_set if stored is not None else {}) or {})
        .get("evidence_version") or "1"
    )
    refs: list[dict] = []
    for ref in frozen["manifest"].get("refs", []):
        kind = str(ref.get("kind") or "")
        identifier = str(ref.get("id") or "")
        if not kind or not identifier:
            continue
        if kind == "claim":
            matched = next((c for c in claims if c.id == identifier), None)
            version = matched.version_revision if matched else ref.get("version")
        else:
            version = ref.get("version")
        # Non-versioned entities (goal/decision/ledger) are tracked at entity
        # level: version "0" means "any revision", invalidated by id.
        edge_version = version if version is not None else "0"
        await dependency.register(
            db, owner, kind, identifier, edge_version,
            # Bind to the stable evidence version, not the mutable entity
            # revision, so status/progress writes cannot drop the grant.
            "plan", plan.id, plan_version, "analysis_input",
        )
        refs.append({"kind": kind, "source_id": identifier, "source_version": str(edge_version)})
    # D2: the Advice receipt binds the frozen ContextManifest actually used to
    # produce this draft: what was selected, its budget/target and the exact
    # authorisation fingerprint. It is body-free and survives source changes.
    # Two distinct business facts are kept side by side (never merged):
    #  - ``selection``/manifest: what the user authorised the assistant to read;
    #  - ``generation_receipt``: which model run produced the adopted advice,
    #    on which exact evidence subset, and which suggestion revision was used.
    # A claimed model receipt is verified against a real server-side task; an
    # arbitrary client dict is never accepted as trusted provenance.
    client_receipt = getattr(data, "generation_receipt", None) or {}
    receipt = await verify_generation_receipt(
        db, owner, getattr(data, "generation_receipt", None),
        manifest_fingerprint=data.manifest_fingerprint, manifest_refs=refs,
        adopted_actions=[action.model_dump(mode="json") for action in data.actions],
        option=client_receipt.get("option") if isinstance(client_receipt, dict) else None,
    )
    if receipt and not receipt.get("text_verified"):
        receipt["generation_source"] = (
            "model_task_user_edited" if receipt.get("user_edited")
            else "model_task_unproven"
        )
    advice = {
        "manifest_fingerprint": data.manifest_fingerprint,
        "manifest": frozen["manifest"],
        "statement": "采纳为可编辑计划草稿",
        "limitations": ["本地确定性建议，需用户编辑并显式授权后才能外发或激活"],
        "pipeline": PIPELINE,
        # Trusted generation receipt (body-free IDs only). When absent this is
        # an explicitly local deterministic suggestion, not a model inference.
        "generation_receipt": receipt,
        "generation_source": (
            receipt.get("generation_source") if receipt else "local_deterministic"
        ),
        "receipt_contract": RECEIPT_CONTRACT,
        "adopted_evidence_refs": refs,
        "adopted_revision": 1,
    }
    stored.input_revision_set = {
        **(stored.input_revision_set or {}),
        "evidence_refs": refs,
        "provenance": "derived" if refs else "manual_independent",
        "advice": advice,
        "evidence_version": plan_version,
    }
    # K12: mark generated action text with the exact manifest inputs it came
    # from so privacy erasure can clear copied descriptions without string
    # matching while preserving action IDs, minutes and dependencies.
    from app.services import personal_text_provenance as text_provenance

    provenance_sources = [
        {"kind": ref["kind"], "id": ref["source_id"],
         "version": ref.get("source_version")}
        for ref in refs
    ]
    action_fields = {
        f"actions.{action['id']}.{field}": text_provenance.field_entry(
            provenance_sources,
            origin="model_derived" if receipt else "adopted_derived",
        )
        for action in stored.actions
        for field in ("title", "expected_outcome")
    } if provenance_sources else {}
    if action_fields:
        await planning.set_generated_fields(db, owner, "plan", stored.id, action_fields)
    await db.flush()
    return {
        "pipeline": PIPELINE,
        "plan": plan.model_dump(mode="json"),
        "provenance": "dependent",
        "evidence_refs": refs,
        "manifest": frozen["manifest"],
        "advice": advice,
    }


async def require_current(db: AsyncSession, owner: str, plan_id: str, revision: int) -> None:
    """A plan with invalid evidence may be shown but never newly activated."""
    from app.models.personal_planning import PersonalPlan

    plan = await db.get(PersonalPlan, plan_id)
    if plan is None or plan.user_id != owner:
        raise ActionAdoptionError("找不到该行动草稿")
    if not await planning.inputs_current(db, plan):
        raise ActionAdoptionError(
            "该行动草稿的认知依据已变化，请先核对或重新独立确认目标"
        )


async def activate(db: AsyncSession, owner: str, data) -> dict:
    await require_current(db, owner, data.plan_id, data.revision)
    result = await planning.activate(db, owner, PlanActivate(
        plan_id=data.plan_id, revision=data.revision,
        revisions=data.revisions, replaces=data.replaces,
    ))
    return {"plan": result.model_dump(mode="json"), "provenance": "dependent"}


async def independently_adopt(db: AsyncSession, owner: str, data) -> dict:
    """Create a fresh manual source and goal after the original evidence is gone.

    The stale dependency edges are deliberately left intact: this is a new
    declaration, not a repair that pretends deleted evidence is still valid.
    """
    prior = await db.get(PersonalGoal, data.original_goal_id, populate_existing=True)
    if prior is None or prior.user_id != owner or prior.deleted_at is not None:
        raise ActionAdoptionError("原目标不可用")
    claim = await profile.create_claim(
        db, owner,
        ClaimDraft(
            subject_key=f"custom.independent_goal.{data.original_goal_id[:12]}",
            kind="intention",
            value={"text": data.statement},
            source_refs=["manual:independent_adoption"],
            privacy_scope="personal", allowed_purposes=["self", "planning"],
            date_precision="day", valid_from=datetime.now(UTC).date(),
        ),
        approved=True, request_key=str(data.request_key),
    )
    goal = await planning.create_goal(db, owner, GoalInput(
        request_key=uuid4(), title=data.statement, domain="manual_adoption",
        priority=prior.priority, success_criteria=data.statement,
        status="active",
    ))
    await dependency.register(
        db, owner, "claim", claim.id, claim.version_revision,
        "goal", goal.id, goal.revision, "claim_projection",
    )
    return {
        "pipeline": PIPELINE,
        "provenance": "independently_adopted",
        "original_goal_id": prior.id,
        "claim": claim.model_dump(mode="json"),
        "goal": goal.model_dump(mode="json"),
    }
