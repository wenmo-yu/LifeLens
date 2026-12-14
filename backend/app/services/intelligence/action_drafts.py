"""M3/J5: turn authorized advice into an editable draft, then an explicit plan.

Planning remains the only authority for capacity validation, activation and the
real-minute ledger. This module only freezes the evidence boundary, registers
exact dependencies, and refuses adoption when that boundary has changed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_planning import PersonalGoal, PersonalPlan
from app.runtime.agent import personal_tools
from app.schemas.personal_planning import GoalInput, PlanActivate, PlanInput
from app.schemas.personal_profile import ClaimDraft
from app.services import personal_dependency as dependency
from app.services import personal_planning as planning
from app.services import personal_profile as profile

PIPELINE = "assistant-action-adoption-1"


class ActionAdoptionError(ValueError):
    """Authorization, dependency or planning authority rejected the adoption."""


async def create_draft(db: AsyncSession, owner: str, data) -> dict:
    """Create a plan draft from a manifest the user has just authorized."""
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
    # D3: register dependencies for EVERY input in the frozen manifest, not only
    # claims. A goal/decision/career/ledger input that later changes must also
    # put this draft into needs-review and block new activation.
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
            "plan", plan.id, plan.revision, "analysis_input",
        )
        refs.append({"kind": kind, "source_id": identifier, "source_version": str(edge_version)})
    stored = await db.get(PersonalPlan, plan.id, populate_existing=True)
    # D2: the Advice receipt binds the frozen ContextManifest actually used to
    # produce this draft: what was selected, its budget/target and the exact
    # authorisation fingerprint. It is body-free and survives source changes.
    # Two distinct business facts are kept side by side (never merged):
    #  - ``selection``/manifest: what the user authorised the assistant to read;
    #  - ``generation_receipt``: which model run produced the adopted advice,
    #    on which exact evidence subset, and which suggestion revision was used.
    receipt = data.generation_receipt if isinstance(data.generation_receipt, dict) else None
    advice = {
        "manifest_fingerprint": data.manifest_fingerprint,
        "manifest": frozen["manifest"],
        "statement": "采纳为可编辑计划草稿",
        "limitations": ["本地确定性建议，需用户编辑并显式授权后才能外发或激活"],
        "pipeline": PIPELINE,
        # Trusted generation receipt (body-free IDs only). When absent this is
        # an explicitly local deterministic suggestion, not a model inference.
        "generation_receipt": receipt,
        "generation_source": "model_task" if receipt else "local_deterministic",
        "adopted_evidence_refs": refs,
        "adopted_revision": 1,
    }
    stored.input_revision_set = {
        **(stored.input_revision_set or {}),
        "evidence_refs": refs,
        "provenance": "derived" if refs else "manual_independent",
        "advice": advice,
    }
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
    if not await dependency.active(
        db, owner, "plan", plan_id, child_version=revision,
    ):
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
