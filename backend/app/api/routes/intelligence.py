"""Canonical M1 cognition API: /api/v1/personal/intelligence.

The production route for finding creation, review and capability reporting.
Legacy insight routes will delegate here after the M1.4 switchover.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query

from app.api.routes.personal_records import (
    Auth,
    PrivateJSONResponse,
    Session,
    personal_owner,
    personal_principal,
)
from app.schemas.intelligence import (
    ActionDraftActivateIn,
    ActionDraftIn,
    CapabilityRead,
    DecisionRead,
    FindingDecisionIn,
    FindingRead,
    IndependentGoalIn,
    JobAuthorizeIn,
    JobControlIn,
    JobLedgerRead,
    JobPreviewIn,
    JobPreviewRead,
    JobRead,
    JobReauthorizeIn,
    JobUnitRead,
    ManualFindingIn,
    ReviewFeedbackIn,
    ReviewFeedbackRevision,
    SynthesisIn,
    TopicMergeIn,
    TopicRenameIn,
    TopicSplitIn,
)
from app.services.intelligence import (
    action_drafts,
    adoption,
    analysis,
    changes,
    findings,
    reflection_loop,
)
from app.services.intelligence import interview_policy as interview
from app.services.intelligence import source_refs as refs
from app.services.intelligence import synthesis as synthesis_service
from app.services.intelligence import topics as topic_service

router = APIRouter(
    prefix="/personal/intelligence", default_response_class=PrivateJSONResponse
)


def _error(exc: Exception) -> HTTPException:
    from app.api.errors import api_error

    return api_error(exc)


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


@router.get("/topics")
async def list_topics(db: Session, authorization: Auth = None):
    owner = await personal_owner(db, authorization, "read")
    return await topic_service.list_topics(db, owner)


@router.get("/topics/candidates")
async def similar_topic_candidates(
    db: Session, authorization: Auth = None, limit: int = Query(10, ge=1, le=50)
):
    owner = await personal_owner(db, authorization, "read")
    return await topic_service.similar_candidates(db, owner, limit=limit)


@router.get("/topics/{topic_id}/timeline")
async def topic_timeline(
    topic_id: str, db: Session, authorization: Auth = None,
    offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
):
    owner = await personal_owner(db, authorization, "read")
    return await topic_service.topic_timeline(
        db, owner, topic_id=topic_id, offset=offset, limit=limit
    )


@router.post("/topics/rename")
async def rename_topic(
    payload: TopicRenameIn, topic_id: str, db: Session, authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await topic_service.rename_topic(
            db, owner, topic_id, payload.label, payload.expected_revision
        )
        await db.commit()
        return result
    except (LookupError, ValueError) as exc:
        raise _error(exc) from exc


@router.post("/topics/merge")
async def merge_topics(
    payload: TopicMergeIn, db: Session, authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await topic_service.merge_topics(
            db, owner, payload.source_topic_id, payload.target_topic_id,
            expected_source_revision=payload.expected_source_revision,
            expected_target_revision=payload.expected_target_revision,
        )
        await db.commit()
        return result
    except (LookupError, ValueError) as exc:
        raise _error(exc) from exc


@router.post("/topics/split")
async def split_topic(
    payload: TopicSplitIn, topic_id: str, db: Session, authorization: Auth = None,
):
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await topic_service.split_topic(
            db, owner, topic_id, payload.finding_ids, payload.label,
            expected_revision=payload.expected_revision,
        )
        await db.commit()
        return result
    except (LookupError, ValueError) as exc:
        raise _error(exc) from exc


@router.get("/changes")
async def list_changes(
    db: Session, authorization: Auth = None,
    offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
):
    owner = await personal_owner(db, authorization, "read")
    return await changes.change_feed(db, owner, offset=offset, limit=limit)


@router.get("/synthesis")
async def list_synthesis(
    db: Session, authorization: Auth = None,
    offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
):
    owner = await personal_owner(db, authorization, "read")
    return await synthesis_service.synthesize_page(db, owner, offset, limit)


@router.post("/synthesis/prepare")
async def prepare_synthesis(
    payload: SynthesisIn, db: Session, authorization: Auth = None,
):
    """Read-only L3 authorisation preview: real bounded payload + recipient.

    No provider call and no database write. The fingerprint must be echoed by
    the user in POST /synthesis before any synthesis task is created.
    """
    actor = await personal_principal(db, authorization, "read")
    owner = actor.user_id
    from app.services import personal_decision_model as gateway

    target = gateway.model_target()
    target_dict = {
        "provider": target.provider, "model": target.model,
        "endpoint": target.endpoint, "max_output_tokens": target.max_output_tokens,
    } if target else {}
    try:
        return await synthesis_service.authorization_preview(
            db, owner, payload.topic_id, target=target_dict,
            token_id=actor.token_id,
        )
    except (LookupError, ValueError) as exc:
        raise _error(exc) from exc


@router.post("/synthesis")
async def create_synthesis(
    payload: SynthesisIn, db: Session, authorization: Auth = None,
):
    actor = await personal_principal(db, authorization, "write")
    owner = actor.user_id
    from app.services import personal_decision_model as gateway

    target = gateway.model_target()
    target_dict = {
        "provider": target.provider, "model": target.model,
        "endpoint": target.endpoint, "max_output_tokens": target.max_output_tokens,
    } if target else {}
    try:
        if payload.level == "L3":
            # B1: L3 no longer calls the provider inline. It creates an
            # authorised IntelligenceJob on the shared worker/budget protocol.
            if not payload.fingerprint or not payload.request_key:
                raise synthesis_service.SynthesisError(
                    "L3 需要先预览并显式授权（需 fingerprint 与 request_key）"
                )
            result = await synthesis_service.prepare_job(
                db, owner, payload.topic_id, target=target_dict,
                request_key=str(payload.request_key),
                expected_fingerprint=payload.fingerprint,
                token_id=actor.token_id,
            )
        else:
            result = await synthesis_service.synthesize_local(db, owner, payload.topic_id)
        await db.commit()
        return result
    except (LookupError, ValueError) as exc:
        raise _error(exc) from exc


@router.get("/interview/questions")
async def interview_questions(
    db: Session, authorization: Auth = None,
    offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
):
    owner = await personal_owner(db, authorization, "read")
    return await interview.question_candidates(db, owner, offset=offset, limit=limit)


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
            mode=payload.mode,
        )
    except (analysis.AnalysisError, refs.RefError, ValueError) as exc:
        raise _error(exc) from exc
    return JobPreviewRead(
        fingerprint=result["fingerprint"], level=result["level"],
        purpose=result["purpose"], target_count=len(result["target_refs"]),
        segment_count=len(result["segments"]), budget=result["budget"],
        pipeline_version=result["pipeline_version"],
        model_fingerprint=result["recipient"],
        mode=result["mode"],
        eligible=result.get("eligible", []),
        selected=result.get("selected", []),
        omitted=result.get("omitted", []),
        excluded=result.get("excluded", []),
        recipient=result.get("recipient"),
        operation=result.get("operation", "extract"),
        expires_in_seconds=result.get("expires_in_seconds", 0),
        reserve_upper_bound=result.get("reserve_estimate", 0),
        segments=[
            {
                "coverage_key": segment.get("coverage_key"),
                "group_key": segment.get("group_key"),
                "status": segment.get("status", "eligible"),
                "reason": segment.get("reason"),
                "shown": segment.get("shown", []),
                "evidence_digest": segment.get("evidence_digest"),
                "outbound_digest": segment.get("outbound_digest"),
                "payload_digest": segment.get("payload_digest"),
                "input_upper_bound": segment.get("input_upper_bound", 0),
                "output_upper_bound": segment.get("output_upper_bound", 0),
                "reserve_upper_bound": segment.get("reserve_upper_bound", 0),
            }
            for segment in result.get("segments", [])
        ],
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
            mode=payload.mode,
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


@router.get("/jobs", response_model=list[JobRead])
async def list_jobs(
    db: Session,
    authorization: Auth = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[JobRead]:
    owner = await personal_owner(db, authorization, "read")
    return [JobRead(**row) for row in await analysis.list_jobs(db, owner, limit, offset)]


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


@router.post("/jobs/{job_id}/reauthorize/preview")
async def preview_job_reauthorize(
    job_id: str,
    db: Session,
    authorization: Auth = None,
) -> dict:
    """Freeze a re-authorisation preview from the job's own scope and budget."""
    from app.services import personal_decision_model as gateway

    actor = await personal_principal(db, authorization, "write")
    target = gateway.model_target()
    target_dict = {
        "provider": target.provider, "model": target.model,
        "endpoint": target.endpoint, "max_output_tokens": target.max_output_tokens,
    } if target else {}
    try:
        return await analysis.preview_reauthorize(
            db, actor.user_id, job_id, target=target_dict, token_id=actor.token_id,
        )
    except (analysis.AnalysisError, refs.RefError, ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/jobs/{job_id}/reauthorize", response_model=JobRead)
async def reauthorize_job(
    job_id: str,
    payload: JobReauthorizeIn,
    db: Session,
    authorization: Auth = None,
) -> JobRead:
    """Re-preview and explicitly confirm the current authority before resuming."""
    from app.services import personal_decision_model as gateway

    actor = await personal_principal(db, authorization, "write")
    owner = actor.user_id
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
            target=target_dict, mode=payload.mode,
            token_id=actor.token_id,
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


@router.post("/action-drafts", status_code=201)
async def create_action_draft(
    payload: ActionDraftIn, db: Session, authorization: Auth = None,
) -> dict:
    """Adopt user-edited advice as a draft; activation stays a separate choice."""
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await action_drafts.create_draft(db, owner, payload)
        await db.commit()
        return result
    except (ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/action-drafts/activate")
async def activate_action_draft(
    payload: ActionDraftActivateIn, db: Session, authorization: Auth = None,
) -> dict:
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await action_drafts.activate(db, owner, payload)
        await db.commit()
        return result
    except (ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/goals/independently-adopt", status_code=201)
async def independently_adopt_goal(
    payload: IndependentGoalIn, db: Session, authorization: Auth = None,
) -> dict:
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await action_drafts.independently_adopt(db, owner, payload)
        await db.commit()
        return result
    except (ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/review-feedback", status_code=201)
async def record_review_feedback(
    payload: ReviewFeedbackIn, db: Session, authorization: Auth = None,
) -> dict:
    owner = await personal_owner(db, authorization, "write")
    try:
        result = await reflection_loop.record_feedback(db, owner, payload)
        await db.commit()
        return result
    except (ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.post("/review-feedback/{feedback_id}/revision")
async def revise_review_feedback(
    feedback_id: str,
    payload: ReviewFeedbackRevision,
    db: Session,
    authorization: Auth = None,
) -> dict:
    owner = await personal_owner(db, authorization, "write")
    from app.services.intelligence import reflection_loop

    try:
        result = await reflection_loop.revise_feedback(db, owner, feedback_id, payload)
        await db.commit()
        return result
    except (ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.delete("/review-feedback/{feedback_id}")
async def withdraw_review_feedback(
    feedback_id: str,
    db: Session,
    authorization: Auth = None,
) -> dict:
    owner = await personal_owner(db, authorization, "delete")
    from app.services.intelligence import reflection_loop

    try:
        result = await reflection_loop.withdraw_feedback(db, owner, feedback_id)
        await db.commit()
        return result
    except (ValueError, LookupError) as exc:
        raise _error(exc) from exc


@router.get("/review-changes")
async def review_changes(
    db: Session,
    authorization: Auth = None,
    review_id: str | None = None,
    purpose: Annotated[Literal["review", "export"], Query()] = "review",
) -> dict:
    owner = await personal_owner(db, authorization, "read")
    try:
        return await reflection_loop.change_summary(
            db, owner, review_id=review_id, purpose=purpose,
        )
    except (ValueError, LookupError) as exc:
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
