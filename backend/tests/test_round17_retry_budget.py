"""Round-17 R07/R08: one retry authority and honest non-positive budgets."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.models.intelligence_job import IntelligenceJob, IntelligenceUnit
from app.services.intelligence import analysis, migration, tokens

OWNER = "round17-retry-owner"


async def test_nonpositive_budget_never_inherits_model_ceiling():
    for remaining in (0, -1, -100):
        assert tokens.output_upper_bound(
            model_max=1024, budget_remaining=remaining,
        ) == 0
    assert tokens.output_upper_bound(model_max=1024, budget_remaining=300) == 300
    assert tokens.output_upper_bound(
        model_max=1024, budget_remaining=300, requested=128,
    ) == 128


async def _job(db, state: str = "failed") -> IntelligenceJob:
    job = IntelligenceJob(
        id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
        fingerprint="f", authorization_fingerprint="f", target_fingerprint="t",
        manifest_hash="m", execution_state=state, budget=1000,
        created_at=datetime.now(UTC),
    )
    db.add(job)
    await db.flush()
    return job


async def _unit(db, job: IntelligenceJob, status: str, revision: int) -> IntelligenceUnit:
    unit = IntelligenceUnit(
        id=str(uuid4()), job_id=job.id, user_id=OWNER, position=0,
        authorized_revision=revision, context_hash="c", coverage_key="k",
        status=status, created_at=datetime.now(UTC),
    )
    db.add(unit)
    await db.flush()
    return unit


@pytest.mark.asyncio
async def test_job_control_retry_rejects_unknown_like_job_retry(session_factory, monkeypatch):
    async def _ready(*args, **kwargs):
        return None

    monkeypatch.setattr(migration, "require_owner_ready", _ready)
    async with session_factory() as db:
        job = await _job(db)
        await _unit(db, job, "unknown", job.revision)
        with pytest.raises(analysis.AnalysisError, match="结果未知"):
            await analysis.job_control(db, OWNER, job.id, "retry")


@pytest.mark.asyncio
async def test_retry_never_requeues_old_authorization_revision(session_factory, monkeypatch):
    async def _ready(*args, **kwargs):
        return None

    monkeypatch.setattr(migration, "require_owner_ready", _ready)
    async with session_factory() as db:
        job = await _job(db)
        await _unit(db, job, "failed", job.revision + 1)
        with pytest.raises(analysis.AnalysisError, match="没有可重试"):
            await analysis.job_retry(db, OWNER, job.id)
