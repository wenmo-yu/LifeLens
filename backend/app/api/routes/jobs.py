from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.models.job_analysis import JobAnalysis
from app.runtime.store import StaleInput
from app.schemas.job import JobAnalysisRead, JobAnalyzeRequest
from app.security import authorize_user
from app.services.jobs import analyze_job, job_analysis_is_current, job_inputs
from app.services.profile_state import read_build_status

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]


@router.post("/analyze", response_model=JobAnalysisRead)
async def create_analysis(
    payload: JobAnalyzeRequest,
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
) -> JobAnalysisRead:
    await authorize_user(
        session,
        user_id=payload.user_id,
        authorization=authorization,
        required_scope="write",
    )
    try:
        return await analyze_job(session, **payload.model_dump())
    except StaleInput as exc:
        raise HTTPException(409, "Inputs changed. Analyze the JD again.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("")
async def list_analyses(
    user_id: str,
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
    q: Annotated[str, Query(max_length=160)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 15,
) -> dict:
    await authorize_user(
        session, user_id=user_id, authorization=authorization, required_scope="read",
    )
    redacted = JobAnalysis.report["privacy_redacted"].as_boolean()
    query = select(JobAnalysis).where(
        JobAnalysis.user_id == user_id, or_(redacted.is_(None), redacted.is_(False)),
    )
    if q.strip():
        query = query.where(
            func.lower(JobAnalysis.title).contains(q.strip().lower(), autoescape=True),
        )
    rows = list(await session.scalars(
        query.order_by(JobAnalysis.created_at.desc(), JobAnalysis.id.desc())
        .offset(offset).limit(limit + 1)
    ))
    profile, valid_ids = await job_inputs(session, user_id, require_profile=False)
    state = await read_build_status(session, user_id)
    return {
        "items": [{
            "id": row.id,
            "title": row.title,
            "created_at": row.created_at.isoformat(),
            "freshness": "current" if job_analysis_is_current(row, profile, valid_ids, state)
            else "historical",
        } for row in rows[:limit] if not row.privacy_redacted],
        "has_more": len(rows) > limit,
    }


@router.get("/{analysis_id}", response_model=JobAnalysisRead)
async def get_analysis(
    analysis_id: str,
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
) -> JobAnalysisRead:
    analysis = await session.get(JobAnalysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="Job analysis not found")
    await authorize_user(
        session,
        user_id=analysis.user_id,
        authorization=authorization,
        required_scope="read",
    )
    if analysis.privacy_redacted:
        raise HTTPException(410, "Job analysis was removed for privacy")
    return JobAnalysisRead.model_validate(analysis)
