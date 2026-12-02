"""Save learning progress on behalf of a verified user."""

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.evidence import Evidence
from app.models.job_analysis import JobAnalysis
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
    expected_revision: int | None = Field(default=None, ge=0)


class ProgressConflict(ValueError):
    """The persisted stage was changed since the supplied revision."""


class LearningPlanNotFound(ValueError):
    """A saved, owned and readable plan is required."""


async def owned_plan(session: AsyncSession, user_id: str, plan_id: str) -> JobAnalysis:
    plan = await session.scalar(select(JobAnalysis).where(
        JobAnalysis.user_id == user_id, JobAnalysis.id == plan_id,
    ))
    if plan is None or plan.privacy_redacted:
        raise LearningPlanNotFound("Learning plan not found")
    return plan


def progress_item(row: LearningProgress) -> dict:
    return {
        "id": row.id,
        "skill": row.skill, "stage": row.stage, "status": row.status, "revision": row.revision,
        "actual_hours": row.actual_hours, "evidence_ids": row.evidence_ids, "note": row.note,
    }


async def read_progress(session: AsyncSession, user_id: str, plan_id: str) -> dict:
    plan = await owned_plan(session, user_id, plan_id)
    stages = {(step["stage"], step["skill"]) for step in plan.learning_path}
    rows = await session.scalars(select(LearningProgress).where(
        LearningProgress.user_id == user_id, LearningProgress.plan_id == plan_id,
    ).order_by(LearningProgress.stage))
    return {
        "plan_id": plan.id, "title": plan.title, "stages": plan.learning_path,
        "items": [progress_item(row) for row in rows if (row.stage, row.skill) in stages],
    }


async def save_progress(
    session: AsyncSession, user_id: str, plan_id: str, payload: ProgressCreate,
) -> LearningProgress:
    if payload.status not in ALLOWED_STATUS:
        raise ValueError(f"status must be one of {sorted(ALLOWED_STATUS)}")
    await check_write_scope(session, user_id)
    plan = await owned_plan(session, user_id, plan_id)
    if not any(
        step["stage"] == payload.stage and step["skill"] == payload.skill
        for step in plan.learning_path
    ):
        raise ValueError("The skill and stage must match the saved learning plan")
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
    current_revision = existing.revision if existing is not None else 0
    if payload.expected_revision is not None and payload.expected_revision != current_revision:
        raise ProgressConflict("Learning progress changed. Reload the latest revision.")
    changes = payload.model_dump(
        exclude_unset=True, exclude={"skill", "stage", "expected_revision"},
    )
    if existing is None:
        existing = LearningProgress(
            user_id=user_id, plan_id=plan_id, skill=payload.skill, stage=payload.stage,
        )
        session.add(existing)
    elif any(getattr(existing, key) != value for key, value in changes.items()):
        existing.revision += 1
    for key, value in changes.items():
        setattr(existing, key, value)
    await session.flush()
    return existing
