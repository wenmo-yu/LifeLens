"""Round-22 R02: re-authorisation is frozen to the target job's own scope."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.intelligence_job import IntelligenceAttempt, IntelligenceJob
from app.services.intelligence import analysis
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio
OWNER = "round22-preview-owner"


async def _seed_record(db, text: str) -> dict:
    from app.models.personal_record import PersonalRecord, PersonalRecordVersion

    record_id = str(uuid4())
    db.add(PersonalRecord(
        id=record_id, user_id=OWNER, request_key=str(uuid4()),
        recorded_at=datetime.now(UTC), revision=1,
    ))
    db.add(PersonalRecordVersion(
        record_id=record_id, revision=1, body=text,
        event_date=date(2026, 9, 8), source_note="self_note",
    ))
    await db.flush()
    return {
        "kind": "record", "source_id": record_id, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support",
        "category": "preference", "modality": "assertion", "input_id": "r01",
    }


def _target() -> dict:
    return {
        "provider": "local", "model": "m1-test-model",
        "endpoint": "http://127.0.0.1:9/v1/chat/completions",
        "max_output_tokens": 512,
    }


async def _paused_job(db):
    original = await _seed_record(db, "我比较喜欢上午集中学习。")
    other = await _seed_record(db, "另一段完全独立的本人记录。")
    preview = await analysis.preview(
        db, OWNER, refs=[original], level="L1", target=_target(), budget=4000,
        token_id="t1",
    )
    result = await analysis.authorize(
        db, OWNER, request_key=str(uuid4()), preview_data=preview, token_id="t1",
    )
    job = await db.scalar(select(IntelligenceJob).where(IntelligenceJob.id == result["id"]))
    job.execution_state = "paused"
    await db.flush()
    return job, original, other, preview


async def test_reauthorize_preview_comes_from_job_scope(session_factory):
    async with session_factory() as db:
        job, original, _other, preview = await _paused_job(db)
        frozen = await analysis.preview_reauthorize(
            db, OWNER, job.id, target=_target(), token_id="t1",
        )
        assert frozen["job_id"] == job.id
        assert frozen["revision"] == job.revision
        assert frozen["scope"]["refs"] == job.target_snapshot["target_refs"]
        assert frozen["scope"]["refs"][0]["source_id"] == original["source_id"]
        assert frozen["scope"]["budget"] == job.budget
        assert frozen["fingerprint"] == preview["fingerprint"]


async def test_reauthorize_rejects_changed_scope_and_budget(session_factory):
    async with session_factory() as db:
        job, original, other, preview = await _paused_job(db)
        common = dict(
            request_key=str(uuid4()), fingerprint=preview["fingerprint"],
            level="L1", purpose="self", budget=job.budget,
            target=_target(), token_id="t1", mode="incremental",
        )
        with pytest.raises(analysis.AnalysisError, match="原任务范围"):
            await analysis.reauthorize_job(
                db, OWNER, job.id, refs=[other], **common,
            )
        with pytest.raises(analysis.AnalysisError, match="剩余预算"):
            await analysis.reauthorize_job(
                db, OWNER, job.id, refs=[original], **{**common, "budget": job.budget + 1},
            )


async def test_spent_budget_is_excluded_from_reauthorize_preview(session_factory):
    async with session_factory() as db:
        job, _original, _other, _preview = await _paused_job(db)
        db.add(IntelligenceAttempt(
            id=str(uuid4()), job_id=job.id, unit_id=f"{job.id}-unit",
            attempt_no=1, user_id=OWNER, payload_hash="h" * 64,
            target_fingerprint=job.target_fingerprint,
            reserved_tokens=750, billing_state="held", dispatch_state="sent",
            started_at=datetime.now(UTC),
        ))
        await db.flush()
        frozen = await analysis.preview_reauthorize(
            db, OWNER, job.id, target=_target(), token_id="t1",
        )
        assert frozen["scope"]["budget"] == job.budget - 750
