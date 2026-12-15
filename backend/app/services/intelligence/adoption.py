"""M1 confirmation transaction (M1.2).

``confirm_finding`` follows the exact order in the M1 spec: owner/session lock,
idempotency replay, load current version for update, assert expected revisions,
re-verify exact citations, generate a new Finding version, upsert the Claim via
the trusted internal proof, register exact dependencies, then write the receipt.
The caller/route owns commit; this module only flushes.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_finding import (
    FindingCitation,
    FindingDecision,
    PersonalFinding,
    PersonalFindingVersion,
)
from app.runtime.store import check_write_scope
from app.services import personal_dependency as dependency
from app.services import personal_profile as profile
from app.services.intelligence import findings

PURPOSE_SCOPES = {"self", "planning", "export"}
_STATUS_MAP = {"confirm": "confirmed", "reject": "rejected", "withdraw": "withdrawn"}


class AdoptionError(ValueError):
    pass


def _utc() -> datetime:
    return datetime.now(UTC)


def _digest(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


async def _replay(
    db: AsyncSession, receipt: FindingDecision, digest: str
) -> dict | None:
    if receipt.input_digest != digest or receipt.receipt_state != "active":
        raise AdoptionError("该审核请求已用于其他内容")
    finding = await db.get(PersonalFinding, receipt.finding_id)
    if finding is None or finding.user_id != receipt.user_id:
        raise AdoptionError("认知候选不可用")
    # A deleted/withdrawn finding must never be revived by an old receipt.
    if finding.status in ("withdrawn", "deleted"):
        raise AdoptionError("该认知候选已撤回")
    return {
        "finding_id": receipt.finding_id,
        "revision": receipt.result_finding_revision,
        "status": receipt.decision,
        "claim_id": receipt.result_claim_id,
        "claim_version": receipt.result_claim_version,
        "replayed": True,
    }


def _validate_decision(decision: str, purposes: list[str] | None) -> None:
    if decision not in ("confirm", "reject", "withdraw", "reopen"):
        raise AdoptionError("无效的审核决定")
    if purposes:
        if any(purpose not in PURPOSE_SCOPES for purpose in purposes):
            raise AdoptionError("无效的用途")
        if any(purpose != "self" for purpose in purposes):
            # Purposes other than self require a non-sensitive scope and are
            # validated together by ClaimUse in profile.upsert_from_finding.
            pass


async def confirm_finding(
    db: AsyncSession,
    owner: str,
    *,
    request_key: str,
    finding_id: str,
    expected_finding_revision: int,
    expected_statement_hash: str | None = None,
    expected_evidence_revision: int | None = None,
    expected_claim_entity_revision: int | None = None,
    decision: str = "confirm",
    approved_statement: str | None = None,
    category: str | None = None,
    modality: str | None = None,
    applicability: str = "unknown",
    valid_from: object | None = None,
    valid_to: object | None = None,
    date_precision: str = "unknown",
    scene_scope: str | None = None,
    purposes: list[str] | None = None,
    privacy_scope: str = "personal",
    edit_mode: str = "same_meaning",
    claim_kind: str | None = None,
    claim_subject_key: str | None = None,
    extra_source_refs: list[str] | None = None,
) -> dict:
    """Run one idempotent review decision in the caller's transaction."""
    await check_write_scope(db, owner)
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner)
    except migration_service.OwnerMigrationRequired as exc:
        raise AdoptionError(str(exc)) from exc
    if privacy_scope == "sensitive" and any(purpose != "self" for purpose in purposes):
        raise AdoptionError("私密认知只可用于个人助手")
    _validate_decision(decision, purposes)
    purposes = purposes or []
    if edit_mode not in ("same_meaning", "independent_self_report"):
        raise AdoptionError("无效的编辑模式")

    from datetime import date as _date

    parsed_from = _date.fromisoformat(valid_from) if isinstance(valid_from, str) else valid_from
    parsed_to = _date.fromisoformat(valid_to) if isinstance(valid_to, str) else valid_to
    if parsed_from and parsed_to and parsed_from >= parsed_to:
        raise AdoptionError("有效区间顺序错误")

    digest_payload = {
        "finding_id": finding_id,
        "expected_finding_revision": expected_finding_revision,
        "expected_statement_hash": expected_statement_hash,
        "expected_evidence_revision": expected_evidence_revision,
        "expected_claim_entity_revision": expected_claim_entity_revision,
        "decision": decision,
        "approved_statement": approved_statement,
        "category": category,
        "modality": modality,
        "applicability": applicability,
        "valid_from": str(parsed_from) if parsed_from else None,
        "valid_to": str(parsed_to) if parsed_to else None,
        "purposes": purposes,
        "privacy_scope": privacy_scope,
        "edit_mode": edit_mode,
    }
    digest = _digest(digest_payload)

    existing = await db.scalar(
        select(FindingDecision).where(
            FindingDecision.user_id == owner,
            FindingDecision.request_key == request_key,
        )
    )
    if existing is not None:
        replayed = await _replay(db, existing, digest)
        if replayed is not None:
            return replayed

    finding = await db.scalar(
        select(PersonalFinding).where(
            PersonalFinding.id == finding_id, PersonalFinding.user_id == owner
        )
    )
    if finding is None or finding.status in ("withdrawn", "deleted"):
        raise AdoptionError("认知候选不存在或已撤回")
    if finding.current_revision != expected_finding_revision:
        raise AdoptionError("认知候选已更新，请重新核对")
    if decision in ("confirm", "reject"):
        if finding.status not in ("needs_review", "needs_revalidation", "confirmed"):
            raise AdoptionError("该认知候选不在可审核状态")

    version = await db.scalar(
        select(PersonalFindingVersion).where(
            PersonalFindingVersion.finding_id == finding.id,
            PersonalFindingVersion.revision == finding.current_revision,
        )
    )
    if version is None or version.known_to is not None:
        raise AdoptionError("认知候选版本不可用")
    if expected_statement_hash and version.statement_hash != expected_statement_hash:
        raise AdoptionError("候选陈述已变化，请重新预览")
    if expected_evidence_revision and version.evidence_revision != expected_evidence_revision:
        raise AdoptionError("证据版本已变化，请重新核对")

    # Re-verify every citation against the authoritative source at decision time.
    verified = await findings.verify_current_citations(db, owner, version)
    if decision == "confirm":
        if not any(item["subject"] == "self" and item["role"] == "support" for item in verified):
            raise AdoptionError("缺少可核对的本人证据，无法确认")

    statement = (approved_statement or version.statement).strip()
    if not statement:
        raise AdoptionError("确认后的陈述不能为空")
    effective_category = category or version.category
    effective_modality = modality or version.modality
    next_revision = finding.current_revision + 1
    now = _utc()

    # Write the review version in the same transaction; no intermediate state leaks.
    await db.execute(
        update(PersonalFindingVersion)
        .where(
            PersonalFindingVersion.finding_id == finding.id,
            PersonalFindingVersion.known_to.is_(None),
        )
        .values(known_to=now)
    )
    review_version = PersonalFindingVersion(
        finding_id=finding.id, revision=next_revision, user_id=owner,
        statement=statement, category=effective_category, modality=effective_modality,
        stance=version.stance, topic_id=version.topic_id,
        scene_scope=scene_scope or version.scene_scope,
        observed_from=version.observed_from, observed_to=version.observed_to,
        date_precision=date_precision, applicability=applicability,
        valid_from=parsed_from, valid_to=parsed_to,
        known_from=now, known_to=None, limitation=version.limitation,
        evidence_revision=version.evidence_revision,
        manifest_hash=version.manifest_hash, pipeline_version=version.pipeline_version,
        quality_state=version.quality_state,
        status_snapshot=_STATUS_MAP.get(decision, decision),
        statement_hash=findings._statement_hash(statement, effective_category, effective_modality),
        rejected=decision == "reject",
        provenance="model_derived",
    )
    db.add(review_version)

    # Carry the verified citations into the new review revision so subsequent
    # re-reviews can re-verify the exact evidence at the current revision.
    from uuid import uuid4

    # C1: an independent new self-report is a NEW statement grounded in the
    # user's fresh confirmation, not an edit of the old citations. It carries
    # no inherited evidence; the link to the old finding is audit-only.
    if edit_mode != "independent_self_report":
        old_citations = await db.scalars(
            select(FindingCitation).where(
                FindingCitation.finding_id == finding.id,
                FindingCitation.finding_revision == version.revision,
                FindingCitation.state == "active",
            )
        )
        for citation in old_citations.all():
            db.add(FindingCitation(
                id=str(uuid4()), user_id=owner,
                finding_id=finding.id, finding_revision=next_revision,
                source_kind=citation.source_kind, source_id=citation.source_id,
                source_version=citation.source_version, origin_hint=citation.origin_hint,
                span_start=citation.span_start, span_end=citation.span_end,
                span_hash=citation.span_hash, subject=citation.subject,
                role=citation.role, identity_revision=citation.identity_revision,
                observed_at=citation.observed_at, ref_key=citation.ref_key, state="active",
            ))
    else:
        review_version.evidence_revision = version.evidence_revision + 1
        review_version.limitation = (
            (version.limitation or "") + "；用户独立新自述，不继承原发现证据。"
        ).strip("；")

    finding.current_revision = next_revision
    finding.updated_at = now

    claim_id: str | None = None
    claim_version: int | None = None
    result_status = _STATUS_MAP.get(decision, decision)

    # CAS is checked BEFORE any write. If the Finding already projected a Claim,
    # the caller's expected entity revision must match the locked row; otherwise
    # another window has already revised it and this decision must abort.
    if finding.claim_id and expected_claim_entity_revision is not None:
        from app.models.personal_profile import PersonalClaim

        entity = await db.scalar(
            select(PersonalClaim).where(
                PersonalClaim.id == finding.claim_id,
                PersonalClaim.user_id == owner,
                PersonalClaim.deleted_at.is_(None),
            ).with_for_update()
        )
        if entity is None or entity.revision != expected_claim_entity_revision:
            raise AdoptionError("档案陈述已在其他窗口更新，请重新核对")

    source_refs = [f"finding:{finding.id}:{next_revision}"]
    # Claim entities only accept the stable ClaimKind vocabulary; broader
    # Finding categories are projected as self_report without losing the
    # category on the Finding version itself.
    from app.schemas.personal_profile import ClaimKind

    claim_kind = (
        (claim_kind or effective_category)
        if (claim_kind or effective_category) in ClaimKind.__args__
        else "self_report"
    )
    subject_key = claim_subject_key or f"custom.finding.{effective_category}"
    if extra_source_refs:
        source_refs = [*source_refs, *extra_source_refs]
    if edit_mode == "independent_self_report":
        # C1: a new independent self-report has its own manual source. It keeps
        # an audit link to the finding id but neither reuses the finding ref as
        # evidence nor registers the old originals as support dependencies.
        source_refs = [f"manual:independent_self_report:{finding.id}"]
        subject_key = f"custom.finding.self_report.{finding.id}"

    if decision == "confirm":
        claim_id, versions, entity_revision = await profile.upsert_from_finding(
            db, owner,
            finding_id=finding.id,
            statement=statement,
            subject_key=subject_key,
            kind=claim_kind,
            source_refs=source_refs,
            privacy_scope=privacy_scope,
            allowed_purposes=purposes,
            date_precision=date_precision,
            valid_from=parsed_from,
            valid_to=parsed_to,
            # An independent new self-report is a distinct knowledge identity;
            # reusing the derived Claim would inherit its scope/audit lineage.
            claim_id=None if edit_mode == "independent_self_report" else finding.claim_id,
            expected_entity_revision=(
                None if edit_mode == "independent_self_report"
                else expected_claim_entity_revision
            ),
            provenance=(
                "manual_independent" if edit_mode == "independent_self_report"
                else "model_derived"
            ),
        )
        claim_version = versions[-1] if versions else None
        finding.claim_id = claim_id
        finding.status = "confirmed"
        result_status = "confirmed"
        # K03: register THIS confirmation's verified evidence on the NEW
        # authoritative fragment (the last revision), not versions[0] which may
        # be a preserved historical piece. Preserved fragments already inherited
        # their own exact edges inside upsert_from_finding.
        if edit_mode != "independent_self_report" and claim_version is not None:
            for item in verified:
                await dependency.register(
                    db, owner,
                    item["kind"], item["source_id"], item["source_version"],
                    "claim", claim_id, claim_version, "source_support",
                )
    elif decision in ("reject", "withdraw"):
        # A rejected/withdrawn finding must not leave a claim that still cites it
        # as current authority. Close the claim fragments it projected.
        if finding.claim_id:
            await profile.withdraw_source_claims(
                db, owner, f"finding:{finding.id}"
            )
        finding.status = "rejected" if decision == "reject" else "withdrawn"

    receipt = FindingDecision(
        user_id=owner, request_key=request_key, finding_id=finding.id,
        input_revision=expected_finding_revision, input_digest=digest,
        decision=result_status, result_finding_revision=next_revision,
        result_claim_id=claim_id, result_claim_version=claim_version,
        receipt_state="active", created_at=now,
    )
    db.add(receipt)
    await db.flush()
    return {
        "finding_id": finding.id,
        "revision": next_revision,
        "status": result_status,
        "claim_id": claim_id,
        "claim_version": claim_version,
        "replayed": False,
    }
