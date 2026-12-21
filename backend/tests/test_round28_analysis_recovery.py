"""Round-28: W18/M36 analysis recovery and incremental coverage regressions."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.intelligence_job import (
    IntelligenceCoverage,
    IntelligenceJob,
    IntelligenceUnit,
)
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services.intelligence import analysis, source_refs

pytestmark = pytest.mark.asyncio
OWNER = "round28-analysis-recovery"


async def _record(db, text: str) -> dict:
    rid = str(uuid4())
    db.add(PersonalRecord(
        id=rid, user_id=OWNER, request_key=str(uuid4()), revision=1,
        recorded_at=datetime.now(UTC),
    ))
    db.add(PersonalRecordVersion(
        record_id=rid, revision=1, body=text,
        event_date=date(2026, 9, 8), source_note="self_note",
    ))
    await db.flush()
    return {
        "kind": "record", "source_id": rid, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": source_refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support", "input_id": "r28",
    }


def _target() -> dict:
    return {
        "provider": "local", "model": "m28-test-model",
        "endpoint": "http://127.0.0.1:9/v1/chat/completions",
        "max_output_tokens": 512,
    }


async def _job(db, ref: dict, label: str):
    preview = await analysis.preview(
        db, OWNER, refs=[ref], level="L1", target=_target(), budget=4000,
    )
    created = await analysis.authorize(
        db, OWNER, request_key=f"r28-{label}", preview_data=preview,
    )
    return created, preview


async def test_w18_retry_only_recovers_failed_batch(session_factory):
    async with session_factory() as db:
        first = await _job(db, await _record(db, "失败批次原文。"), "failed")
        second = await _job(db, await _record(db, "成功批次原文。"), "success")
        failed_job = await db.get(IntelligenceJob, first[0]["id"])
        success_job = await db.get(IntelligenceJob, second[0]["id"])
        failed_job.execution_state = "completed_with_exceptions"
        success_job.execution_state = "completed"
        await db.flush()
        failed_units = (await db.scalars(
            select(IntelligenceUnit).where(IntelligenceUnit.job_id == failed_job.id)
        )).all()
        success_units = (await db.scalars(
            select(IntelligenceUnit).where(IntelligenceUnit.job_id == success_job.id)
        )).all()
        failed_units[0].status = "failed"
        success_units[0].status = "covered"
        await db.flush()

        retried = await analysis.job_retry(db, OWNER, failed_job.id)
        assert retried["execution_state"] == "queued"
        assert retried["revision"] == failed_job.revision
        assert (await db.get(IntelligenceUnit, failed_units[0].id)).status == "queued"

        with pytest.raises(analysis.AnalysisError, match="没有可重试的片段"):
            await analysis.job_retry(db, OWNER, success_job.id)
        assert (await db.get(IntelligenceUnit, success_units[0].id)).status == "covered"
        assert success_job.execution_state == "completed"


async def test_m36_coverage_receipt_excludes_only_completed_segment(session_factory):
    async with session_factory() as db:
        first = await _record(db, "第一批已覆盖原文。")
        second = await _record(db, "第二批待分析原文。")
        preview = await analysis.preview(
            db, OWNER, refs=[first], level="L1", target=_target(), budget=4000,
        )
        covered_key = preview["segments"][0]["coverage_key"]
        db.add(IntelligenceCoverage(
            id=str(uuid4()), user_id=OWNER, coverage_key=covered_key,
            state="success", updated_at=datetime.now(UTC),
        ))
        await db.flush()

        incremental = await analysis.preview(
            db, OWNER, refs=[first, second], level="L1", target=_target(), budget=4000,
        )
        statuses = sorted(segment["status"] for segment in incremental["segments"])
        assert "covered" in statuses
        assert "selected" in statuses
        assert covered_key in incremental["excluded"]
        assert len(incremental["selected"]) == 1
