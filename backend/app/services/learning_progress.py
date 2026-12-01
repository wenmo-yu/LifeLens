"""Save learning progress on behalf of a verified user."""

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.evidence import Evidence
from app.models.learning import LearningProgress
from app.runtime.store import check_write_scope

ALLOWED_STATUS = {"待开始", "进行中", "待提交作品", "已核对", "暂停"}


class ProgressCreate(BaseModel):
    skill: str = Field(min_length=1, max_length=255)
    stage: int = Field(default=1, ge=1, le=50)
    status: str = Field(default="待开始", max_length=30)
    evidence_ids: list[str] = Field(default_factory=list)
    actual_hours: int = Field(default=0, ge=0, le=10000)
    note: str = Field(default="", max_length=2000)


async def save_progress(
    session: AsyncSession, user_id: str, plan_id: str, payload: ProgressCreate,
) -> LearningProgress:
    if payload.status not in ALLOWED_STATUS:
        raise ValueError(f"status must be one of {sorted(ALLOWED_STATUS)}")
    await check_write_scope(session, user_id)
    if payload.evidence_ids:
        found = set(await session.scalars(
            select(Evidence.id).where(
                Evidence.user_id == user_id, Evidence.id.in_(payload.evidence_ids)
            )
        ))
        if not set(payload.evidence_ids) <= found:
            raise ValueError("Progress may only reference your own existing Evidence")
    existing = (
        await session.scalars(
            select(LearningProgress).where(
                LearningProgress.user_id == user_id, LearningProgress.plan_id == plan_id,
                LearningProgress.skill == payload.skill, LearningProgress.stage == payload.stage,
            )
        )
    ).first()
    if existing is None:
        existing = LearningProgress(
            user_id=user_id, plan_id=plan_id, skill=payload.skill, stage=payload.stage,
        )
        session.add(existing)
    existing.status = payload.status
    existing.evidence_ids = list(payload.evidence_ids)
    existing.actual_hours = payload.actual_hours
    existing.note = payload.note
    await session.flush()
    return existing
