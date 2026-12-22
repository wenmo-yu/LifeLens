"""Round-35 D09：预算不足时 worker 明确终止且不发起模型调用。"""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models.intelligence_job import IntelligenceAttempt, IntelligenceUnit
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services.intelligence import analysis, worker
from app.services.intelligence import source_refs as refs
from tests.test_intelligence_resilience import _target

pytestmark = pytest.mark.asyncio
OWNER = "round35-budget"


async def _seed_record(db, text: str) -> dict:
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
        "category": "preference", "modality": "assertion",
        "input_id": "m01",
    }


async def test_d09_insufficient_budget_closes_unit_without_dispatch(session_factory):
    async with session_factory() as db:
        ref = await _seed_record(db, "预算不足场景的合成原文。")
        preview = await analysis.preview(
            db, OWNER, refs=[ref], level="L1", target=_target(), budget=500
        )
        job = await analysis.authorize(
            db, OWNER, request_key=str(uuid4()), preview_data=preview,
        )
        await db.commit()
        unit = await db.scalar(
            select(IntelligenceUnit).where(IntelligenceUnit.job_id == job["id"])
        )
        assert unit is not None and unit.outbound_digest

        # 同任务的前序调用已经预留了大部分额度，足以证明剩余上界不足以再派发。
        db.add(IntelligenceAttempt(
            id=str(uuid4()), job_id=job["id"], unit_id=unit.id,
            attempt_no=1, user_id=OWNER, payload_hash="h" * 64,
            target_fingerprint=job["fingerprint"],
            reserved_tokens=450, billing_state="held", dispatch_state="sent",
            started_at=datetime.now(UTC),
        ))
        await db.commit()

        claim = await worker._claim(db)
        await db.commit()
        assert claim is None, "预算不足时不得领取并派发"
        refreshed = await db.get(IntelligenceUnit, unit.id, populate_existing=True)
        assert refreshed.status == "insufficient_budget"
        from app.models.intelligence_job import IntelligenceJob

        job_row = await db.get(IntelligenceJob, job["id"], populate_existing=True)
        assert job_row is not None and job_row.billing_state == "exhausted"
        attempts = await db.scalar(
            select(func.count(IntelligenceAttempt.id)).where(
                IntelligenceAttempt.job_id == job["id"]
            )
        )
        assert attempts == 1, "不得为新派发创建 held 计费回执"
