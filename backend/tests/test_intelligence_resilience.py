"""M1 remaining local acceptance: in-flight deletion and write-path fault injection."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.intelligence_job import IntelligenceAttempt, IntelligenceCoverage, IntelligenceUnit
from app.models.personal_finding import PersonalFinding
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.runtime import store
from app.services.intelligence import analysis, worker
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio
OWNER = "m1-resilience-owner"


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


def _target() -> dict:
    return {
        "provider": "local", "model": "m1-resilience-model",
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


async def _authorize_and_claim(session_factory, text: str) -> tuple[dict, dict]:
    async with session_factory() as db:
        ref = await _seed_record(db, text)
        preview = await analysis.preview(
            db, OWNER, refs=[ref], level="L1", target=_target(), budget=4000
        )
        await analysis.authorize(
            db, OWNER, request_key=str(uuid4()), preview_data=preview
        )
        await db.commit()
    async with session_factory() as db:
        call = await worker._claim(db)
        await db.commit()
    assert call is not None
    assert call["owner"] == OWNER
    return call, ref


async def _count(db, model) -> int:
    return int(await db.scalar(select(func.count()).select_from(model)) or 0)


async def test_settle_rejects_result_when_source_deleted_in_flight(session_factory, monkeypatch):
    """M17/M20: a sent call whose deletion epoch moved publishes nothing."""

    with monkeypatch.context() as env:
        env.setenv("AI_PROVIDER", "local")
        env.setenv("AI_BASE_URL", "http://127.0.0.1:9/v1")
        env.setenv("AI_MODEL", "m1-resilience-model")
        get_settings.cache_clear()
        text = "我在删除演练中确认上午学习。"
        call, _ref = await _authorize_and_claim(session_factory, text)
        async with session_factory() as db:
            await store.scope(db, OWNER, store.DELETION, bump=True)
            await db.commit()

        output = {"candidates": [{
            "input_id": "m01", "quote": "上午学习", "category": "preference",
            "modality": "assertion",
        }], "abstentions": []}
        async with session_factory() as db:
            published = await worker._settle(
                db, call, output, {"input_tokens": 10, "output_tokens": 5}, None, False
            )
            await db.commit()
        assert published is False

        async with session_factory() as db:
            assert await _count(db, PersonalFinding) == 0
            assert await _count(db, IntelligenceCoverage) == 0
            attempt = await db.get(IntelligenceAttempt, call["attempt_id"])
            assert attempt is not None
            # A late response cannot publish, but its real usage is still
            # accounted for instead of being mislabelled as unknown.
            assert attempt.billing_state == "settled"
            assert attempt.actual_in == 10 and attempt.actual_out == 5
            assert attempt.dispatch_state == "stale"
            assert attempt.error_code == "fence_rejected"
    get_settings.cache_clear()


async def test_finding_write_failure_rolls_back_the_whole_settle(session_factory, monkeypatch):
    """M20: an injected DB failure on the second Finding leaves no partial receipts."""

    with monkeypatch.context() as env:
        env.setenv("AI_PROVIDER", "local")
        env.setenv("AI_BASE_URL", "http://127.0.0.1:9/v1")
        env.setenv("AI_MODEL", "m1-resilience-model")
        get_settings.cache_clear()
        text = "我上午学习。我下午复习。"
        call, _ref = await _authorize_and_claim(session_factory, text)
        output = {"candidates": [
            {"input_id": "m01", "quote": "我上午学习。", "category": "preference",
             "modality": "assertion"},
            {"input_id": "m01", "quote": "我下午复习。", "category": "preference",
             "modality": "assertion"},
        ], "abstentions": []}

        original_create = worker.findings.create
        calls = 0

        async def flaky_create(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("simulated DB failure")
            return await original_create(*args, **kwargs)

        monkeypatch.setattr(worker.findings, "create", flaky_create)
        async with session_factory() as db:
            with pytest.raises(RuntimeError, match="simulated DB failure"):
                await worker._settle(
                    db, call, output, {"input_tokens": 10, "output_tokens": 5}, None, False
                )
            await db.rollback()
        assert calls == 2

        async with session_factory() as db:
            assert await _count(db, PersonalFinding) == 0
            assert await _count(db, IntelligenceCoverage) == 0
            attempt = await db.get(IntelligenceAttempt, call["attempt_id"])
            assert attempt is not None
            assert attempt.billing_state == "held"
            assert attempt.dispatch_state == "sent"
            unit = await db.get(IntelligenceUnit, call["unit_id"])
            assert unit is not None and unit.status == "leased"
    get_settings.cache_clear()
