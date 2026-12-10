"""Canonical M1 cognition API: /api/v1/personal/intelligence.

The production route for finding creation, review and capability reporting.
Legacy insight routes will delegate here after the M1.4 switchover.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.routes.personal_records import (
    Auth,
    PrivateJSONResponse,
    Session,
    personal_owner,
    personal_principal,
)
from app.schemas.intelligence import (
    CapabilityRead,
    DecisionRead,
    FindingDecisionIn,
    FindingRead,
    JobAuthorizeIn,
    JobControlIn,
    JobLedgerRead,
    JobPreviewIn,
    JobPreviewRead,
    JobRead,
    JobReauthorizeIn,
    JobUnitRead,
    ManualFindingIn,
)
from app.services.intelligence import adoption, analysis, findings
from app.services.intelligence import source_refs as refs

router = APIRouter(
    prefix="/personal/intelligence", default_response_class=PrivateJSONResponse
)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc))
    return HTTPException(409, str(exc))


@router.post("/findings/manual", status_code=201, response_model=FindingRead)
async def create_manual_finding(
    payload: ManualFindingIn,
    db: Session,
    authorization: Auth = None,
) -> FindingRead:
    """L0: user selects exact source spans and confirms the candidate text."""
    owner = await personal_owner(db, authorization, "write")
    rows = []
    for ref in payload.refs:
        rows.append({
            "kind": ref.kind,
            "source_id": ref.source_id,
            "source_version": ref.source_version,
            "span_start": ref.span_start,
            "span_end": ref.span_end,
            "span_hash": ref.span_hash,
            "subject": ref.subject,
            "identity_revision": ref.identity_revision,
            "role": ref.role,
            "category": ref.category or payload.category,
            "modality": ref.modality or payload.modality,
            "scene_scope": ref.scene_scope,
            "date_precision": ref.date_precision,
            "applicability": ref.applicability,
            "valid_from": ref.valid_from,
            "valid_to": ref.valid_to,
            "limitation": ref.limitation,
        })
    try:
        created = await findings.create(
            db, owner, refs=rows, statement=payload.statement,
            category=payload.category, modality=payload.modality,
            quality_state=payload.quality_state,
            effect_key=payload.request_key,
        )
        detail = await findings.detail(db, owner, created["finding_id"])
        await db.commit()
    except (findings.FindingError, refs.RefError, ValueError) as exc:
        raise _error(exc) from exc
    return FindingRead(**detail)


@router.get("/findings", response_model=list[FindingRead])
async def list_findings(
    db: Session,
    authorization: Auth = None,
    status: Annotated[str | None, Query(max_length=24)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[FindingRead]:
    owner = await personal_owner(db, authorization, "read")
    rows = await findings.list_findings(db, owner, status=status, limit=limit, offset=offset)
    return [FindingRead(**row) for row in rows]


@router.get("/findings/{finding_id}", response_model=FindingRead)
async def get_finding(
    finding_id: str,
    db: Session,
    authorization: Auth = None,
) -> FindingRead:
    owner = await personal_owner(db, authorization, "read")
    try:
        return FindingRead(**await findings.detail(db, owner, finding_id))
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/findings/{finding_id}/decision", response_model=DecisionRead)
async def decide_finding(
    finding_id: str,
    payload: FindingDecisionIn,
    db: Session,
    authorization: Auth = None,
) -> DecisionRead:
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await adoption.confirm_finding(
            db, owner,
            request_key=payload.request_key,
            finding_id=finding_id,
            expected_finding_revision=payload.expected_finding_revision,
            expected_statement_hash=payload.expected_statement_hash,
            expected_evidence_revision=payload.expected_evidence_revision,
            expected_claim_entity_revision=payload.expected_claim_entity_revision,
            decision=payload.decision,
            approved_statement=payload.approved_statement,
            category=payload.category,
            modality=payload.modality,
            applicability=payload.applicability,
            valid_from=payload.valid_from,
            valid_to=payload.valid_to,
            date_precision=payload.date_precision,
            scene_scope=payload.scene_scope,
            purposes=payload.purposes,
            privacy_scope=payload.privacy_scope,
            edit_mode=payload.edit_mode,
        )
        await db.commit()
    except (
        adoption.AdoptionError, findings.FindingError, refs.RefError,
        ValueError, LookupError,
    ) as exc:
        raise _error(exc) from exc
    return DecisionRead(**result)


@router.get("/capabilities", response_model=list[CapabilityRead])
async def capabilities(db: Session, authorization: Auth = None) -> list[CapabilityRead]:
    """Report the *actual* runtime capability levels. L0 is always available."""
    await personal_owner(db, authorization, "read")
    from app.services import intelligence_capability as cap

    return [CapabilityRead(**item) for item in cap.capability_snapshot()]


@router.post("/jobs/preview", response_model=JobPreviewRead)
async def preview_job(
    payload: JobPreviewIn,
    db: Session,
    authorization: Auth = None,
) -> JobPreviewRead:
    """Freeze an immutable analysis manifest; no model is called."""
    actor = await personal_principal(db, authorization, "write")
    owner = actor.user_id
    from app.services import personal_decision_model as gateway

    rows = [_ref_to_dict(ref) for ref in payload.refs]
    target = gateway.model_target()
    target_dict = {
        "provider": target.provider, "model": target.model,
        "endpoint": target.endpoint, "max_output_tokens": target.max_output_tokens,
    } if target else {}
    try:
        result = await analysis.preview(
            db, owner, refs=rows, level=payload.level, purpose=payload.purpose,
            target=target_dict, budget=payload.budget, token_id=actor.token_id,
        )
    except (analysis.AnalysisError, refs.RefError, ValueError) as exc:
        raise _error(exc) from exc
    return JobPreviewRead(
        fingerprint=result["fingerprint"], level=result["level"],
        purpose=result["purpose"], target_count=len(result["target_refs"]),
        segment_count=len(result["segments"]), budget=result["budget"],
        pipeline_version=result["pipeline_version"],
        model_fingerprint=result["recipient"],
    )


@router.post("/jobs", status_code=201, response_model=JobRead)
async def authorize_job(
    payload: JobAuthorizeIn,
    db: Session,
    authorization: Auth = None,
) -> JobRead:
    """Authorise a previewed manifest. Re-reads sources; changes yield 409."""
    actor = await personal_principal(db, authorization, "write")
    owner = actor.user_id
    from app.services import personal_decision_model as gateway

    rows = [_ref_to_dict(ref) for ref in payload.refs]
    target = gateway.model_target()
    target_dict = {
        "provider": target.provider, "model": target.model,
        "endpoint": target.endpoint, "max_output_tokens": target.max_output_tokens,
    } if target else {}
    # Recompute the preview from the submitted manifest. Any source/version/identity
    # change produces a different fingerprint and is refused, never guessed.
    try:
        current = await analysis.preview(
            db, owner, refs=rows, level=payload.level, purpose=payload.purpose,
            target=target_dict, budget=payload.budget, token_id=actor.token_id,
        )
        if current["fingerprint"] != payload.fingerprint:
            raise HTTPException(409, "资料在预览后发生变化，请重新预览")
        result = await analysis.authorize(
            db, owner, request_key=payload.request_key, preview_data=current
        )
        await db.commit()
    except (analysis.AnalysisError, refs.RefError, ValueError, LookupError) as exc:
        raise _error(exc) from exc
    return JobRead(**result)


@router.get("/jobs/{job_id}", response_model=JobRead)
async def get_job(
    job_id: str,
    db: Session,
    authorization: Auth = None,
) -> JobRead:
    owner = await personal_owner(db, authorization, "read")
    try:
        return JobRead(**await analysis.job_view(db, owner, job_id))
    except LookupError as exc:
        raise _error(exc) from exc


@router.post("/jobs/{job_id}/control", response_model=JobRead)
async def control_job(
    job_id: str,
    payload: "JobControlIn",
    db: Session,
    authorization: Auth = None,
) -> JobRead:
    """Pause, resume, cancel or re-authorise a job under a revision fence."""
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await analysis.job_control(db, owner, job_id, payload.action)
        await db.commit()
    except (analysis.AnalysisError, LookupError, ValueError) as exc:
        raise _error(exc) from exc
    return JobRead(**result)


@router.post("/jobs/{job_id}/reauthorize", response_model=JobRead)
async def reauthorize_job(
    job_id: str,
    payload: JobReauthorizeIn,
    db: Session,
    authorization: Auth = None,
) -> JobRead:
    """Re-preview and explicitly confirm the current authority before resuming."""
    from app.services import personal_decision_model as gateway

    owner = await personal_owner(db, authorization, "write")
    target = gateway.model_target()
    target_dict = {
        "provider": target.provider, "model": target.model,
        "endpoint": target.endpoint, "max_output_tokens": target.max_output_tokens,
    } if target else {}
    try:
        result = await analysis.reauthorize_job(
            db, owner, job_id,
            request_key=payload.request_key, fingerprint=payload.fingerprint,
            refs=[_ref_to_dict(item) for item in payload.refs],
            level=payload.level, purpose=payload.purpose, budget=payload.budget,
            target=target_dict,
        )
        await db.commit()
    except (analysis.AnalysisError, refs.RefError, ValueError, LookupError) as exc:
        raise _error(exc) from exc
    return JobRead(**result)


@router.get("/jobs/{job_id}/units", response_model=list[JobUnitRead])
async def get_job_units(
    job_id: str,
    db: Session,
    authorization: Auth = None,
) -> list[JobUnitRead]:
    owner = await personal_owner(db, authorization, "read")
    try:
        return [JobUnitRead(**row) for row in await analysis.job_units(db, owner, job_id)]
    except LookupError as exc:
        raise _error(exc) from exc


@router.get("/jobs/{job_id}/ledger", response_model=JobLedgerRead)
async def get_job_ledger(
    job_id: str,
    db: Session,
    authorization: Auth = None,
) -> JobLedgerRead:
    owner = await personal_owner(db, authorization, "read")
    try:
        return JobLedgerRead(**await analysis.job_ledger(db, owner, job_id))
    except LookupError as exc:
        raise _error(exc) from exc


def _ref_to_dict(ref) -> dict:
    return {
        "kind": ref.kind, "source_id": ref.source_id,
        "source_version": ref.source_version,
        "span_start": ref.span_start, "span_end": ref.span_end,
        "span_hash": ref.span_hash, "subject": ref.subject,
        "identity_revision": ref.identity_revision, "role": ref.role,
        "category": ref.category, "modality": ref.modality,
        "scene_scope": ref.scene_scope, "date_precision": ref.date_precision,
        "applicability": ref.applicability, "valid_from": ref.valid_from,
        "valid_to": ref.valid_to, "limitation": ref.limitation,
    }
