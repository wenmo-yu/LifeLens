"""M2 §6: balanced modes, real coverage invalidation, CAS retry and fences."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.intelligence_job import (
    IntelligenceAttempt,
    IntelligenceCoverage,
    IntelligenceUnit,
)
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services.intelligence import analysis, worker
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio
OWNER = "m2-analysis-owner"


async def _seed_ref(db, text: str, group: str) -> dict:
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
        "subject": "self", "role": "support", "group_key": group,
        "input_id": "m01",
    }


def _target(model: str = "m2-model") -> dict:
    return {
        "provider": "local", "model": model,
        "endpoint": "http://127.0.0.1:9/v1/chat/completions",
        "max_output_tokens": 512,
    }


class Factory:
    def __init__(self, session_factory):
        self.session_factory = session_factory

    @asynccontextmanager
    async def begin(self):
        async with self.session_factory() as db:
            async with db.begin():
                yield db


async def test_balanced_budget_prefers_every_selected_source(session_factory):
    async with session_factory() as db:
        refs_in = [
            await _seed_ref(db, "来源甲第一段自述。", "group-a"),
            await _seed_ref(db, "来源甲第二段自述。", "group-a"),
            await _seed_ref(db, "来源乙第一段自述。", "group-b"),
            await _seed_ref(db, "来源乙第二段自述。", "group-b"),
            await _seed_ref(db, "来源丙第一段自述。", "group-c"),
            await _seed_ref(db, "来源丙第二段自述。", "group-c"),
        ]
        result = await analysis.preview(
            db, OWNER, refs=refs_in, level="L1", target=_target(),
            # Budget is now a real token ceiling (prompt+schema+output), so the
            # old 500 no longer covers two units honestly. 1200 covers exactly
            # two units and leaves the third unit without a usable output bound.
            budget=1200, mode="incremental",
        )
        assert result["mode"] == "incremental"
        assert result["eligible"]
        groups = {
            next(segment["group_key"] for segment in result["segments"]
                 if segment["coverage_key"] == key)
            for key in result["selected"]
        }
        assert groups == {"group-a", "group-b"}
        assert len(result["selected"]) == 2
        assert {
            item["reason"] for item in result["omitted"]
        } <= {"budget_exhausted", "output_ceiling_too_small"}
        assert result["reserve_estimate"] <= 1200

        job = await analysis.authorize(
            db, OWNER, request_key=str(uuid4()), preview_data=result
        )
        units = (await db.scalars(
            select(IntelligenceUnit).where(IntelligenceUnit.job_id == job["id"])
        )).all()
        assert {unit.status for unit in units} == {"queued", "not_processed_budget"}
        assert {unit.group_key for unit in units if unit.status == "queued"} == groups


async def test_mode_and_model_change_invalidate_coverage_keys(session_factory):
    async with session_factory() as db:
        seed = [await _seed_ref(db, "不同模式必须改变覆盖键。", "mode-group")]
        base = await analysis.preview(
            db, OWNER, refs=seed, level="L1", target=_target(), mode="incremental"
        )
        full = await analysis.preview(
            db, OWNER, refs=seed, level="L1", target=_target(), mode="full"
        )
        switched = await analysis.preview(
            db, OWNER, refs=seed, level="L1", target=_target("changed-model"),
            mode="incremental",
        )
        assert base["coverage_key"] != full["coverage_key"]
        assert base["coverage_key"] != switched["coverage_key"]
        assert base["fingerprint"] != full["fingerprint"]

        key = base["segments"][0]["coverage_key"]
        db.add(IntelligenceCoverage(
            id=str(uuid4()), user_id=OWNER, coverage_key=key,
            state="success", latest_attempt_id=str(uuid4()),
            unit_fingerprint="h", candidate_count=1, updated_at=datetime.now(UTC),
        ))
        await db.flush()
        incremental = await analysis.preview(
            db, OWNER, refs=seed, level="L1", target=_target(), mode="incremental"
        )
        full_again = await analysis.preview(
            db, OWNER, refs=seed, level="L1", target=_target(), mode="full"
        )
        assert key in incremental["excluded"]
        assert incremental["segments"][0]["status"] == "covered"
        assert key not in full_again["excluded"]
        assert full_again["segments"][0]["status"] == "selected"


async def test_two_claims_cannot_double_lease_and_retry_creates_new_attempt(
    session_factory, monkeypatch
):
    with monkeypatch.context() as env:
        env.setenv("AI_PROVIDER", "local")
        env.setenv("AI_BASE_URL", "http://127.0.0.1:9/v1")
        env.setenv("AI_MODEL", "m2-model")
        get_settings.cache_clear()
        text = "失败后重试仍使用同一授权。"
        async with session_factory() as db:
            seed = await _seed_ref(db, text, "retry-group")
            preview = await analysis.preview(
                db, OWNER, refs=[seed], level="L1", target=_target(), budget=4000
            )
            job = await analysis.authorize(
                db, OWNER, request_key=str(uuid4()), preview_data=preview
            )
            await db.commit()

        factory = Factory(session_factory)
        async with factory.begin() as db:
            first = await worker._claim(db)
        assert first is not None
        async with factory.begin() as db:
            assert await worker._claim(db) is None

        async with factory.begin() as db:
            published = await worker._settle(
                db, first, None, {}, "模型暂时失败", False
            )
        assert published is True
        async with factory.begin() as db:
            unit = (await db.scalar(
                select(IntelligenceUnit).where(
                    IntelligenceUnit.job_id == job["id"]
                )
            ))
            assert unit is not None and unit.status == "failed"
            control = await analysis.job_control(db, OWNER, job["id"], "retry")
            assert control["execution_state"] == "queued"

        async with factory.begin() as db:
            second = await worker._claim(db)
        assert second is not None
        assert second["attempt_id"] != first["attempt_id"]
        assert second["fence"] != first["fence"]

        async with factory.begin() as db:
            output = {"candidates": [{
                "input_id": "m01", "quote": "失败后重试", "category": "preference",
                "modality": "assertion",
            }], "abstentions": []}
            await worker._settle(
                db, second, output, {"input_tokens": 10, "output_tokens": 5}, None, False
            )
        async with session_factory() as db:
            attempts = (await db.scalars(
                select(IntelligenceAttempt).where(
                    IntelligenceAttempt.job_id == job["id"]
                ).order_by(IntelligenceAttempt.attempt_no)
            )).all()
            assert [item.attempt_no for item in attempts] == [1, 2]
            assert attempts[0].billing_state == "unknown"
            assert attempts[1].billing_state == "settled"
    get_settings.cache_clear()
