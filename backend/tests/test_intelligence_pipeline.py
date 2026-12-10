"""M1.3 unified extraction pipeline: preview -> authorize -> worker -> findings."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.models.intelligence_job import IntelligenceAttempt, IntelligenceCoverage, IntelligenceUnit
from app.services import personal_decision_model as gateway
from app.services.intelligence import analysis, findings, worker
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio

OWNER = "m1-pipeline-owner"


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
        "category": "preference", "modality": "assertion",
        "input_id": "m01",
    }


def _target() -> dict:
    return {
        "provider": "local", "model": "m1-test-model",
        "endpoint": "http://127.0.0.1:9/v1/chat/completions",
        "max_output_tokens": 512,
    }


async def test_preview_freezes_manifest(session_factory):
    async with session_factory() as db:
        ref = await _seed_record(db, "我比较喜欢上午集中学习。")
        # preview() target dict feeds capability gate; L1 is always available.
        result = await analysis.preview(
            db, OWNER, refs=[ref], level="L1", target=_target(), budget=2000
        )
        assert result["fingerprint"]
        assert len(result["target_refs"]) == 1
        assert len(result["segments"]) == 1
        assert result["model_fingerprint"]

        # A changed span hash must produce a different fingerprint (new preview).
        changed = {**ref, "span_start": 0, "span_end": 3,
                   "span_hash": refs.span_hash("我比较喜", 0, 3)}
        result2 = await analysis.preview(
            db, OWNER, refs=[changed], level="L1", target=_target(), budget=2000
        )
        assert result2["fingerprint"] != result["fingerprint"]


async def test_l2_without_report_is_rejected(session_factory):
    from app.services.intelligence_capability import CapabilityError

    async with session_factory() as db:
        ref = await _seed_record(db, "测试 L2 门禁。")
        with pytest.raises(CapabilityError):
            await analysis.preview(db, OWNER, refs=[ref], level="L2", target=_target())


async def test_worker_l1_produces_finding_and_settles(session_factory, monkeypatch):
    """The provider stub only replaces the remote call; the pipeline stays real."""
    from app.core.config import get_settings

    with monkeypatch.context() as env:
        env.setenv("AI_PROVIDER", "local")
        env.setenv("AI_BASE_URL", "http://127.0.0.1:9/v1")
        env.setenv("AI_MODEL", "m1-test-model")
        get_settings.cache_clear()
        await _run_worker_l1(session_factory, monkeypatch)
    get_settings.cache_clear()


async def _run_worker_l1(session_factory, monkeypatch):
    text = "我计划每周写三次学习笔记。"
    async with session_factory() as db:
        ref = await _seed_record(db, text)
        preview = await analysis.preview(
            db, OWNER, refs=[ref], level="L1", target=_target(), budget=4000
        )
        job = await analysis.authorize(
            db, OWNER, request_key="m1-job-1", preview_data=preview
        )
        assert job["execution_state"] == "queued"
        await db.commit()

    units = []
    async with session_factory() as db:
        units = (await db.scalars(
            select(IntelligenceUnit).where(IntelligenceUnit.job_id == job["id"])
        )).all()
        assert len(units) == 1

    output = {"candidates": [{
        "input_id": "m01", "quote": "每周写三次学习笔记", "category": "intention",
        "modality": "intention", "statement": "模型自由推断（应被 L1 忽略）",
    }], "abstentions": []}

    async def respond(request):
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps(output, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        })

    original = gateway._provider

    def mock(target):
        provider = original(target)
        provider.transport = httpx.MockTransport(respond)
        return provider

    monkeypatch.setattr(gateway, "_provider", mock)

    class Factory:
        @asynccontextmanager
        async def begin(self):
            async with session_factory() as db:
                async with db.begin():
                    yield db

    processed = await worker.process_one(Factory())
    assert processed is True

    async with session_factory() as db:
        # L1 stored the verbatim quote, not the model's free inference.
        page = await findings.list_findings(db, OWNER)
        assert page, "worker 未产生 Finding"
        assert page[0]["statement"] == "每周写三次学习笔记"
        assert page[0]["quality_state"] == "experimental"
        attempts = (await db.scalars(
            select(IntelligenceAttempt).where(
                IntelligenceAttempt.job_id == job["id"]
            )
        )).all()
        assert len(attempts) == 1
        assert attempts[0].billing_state == "settled"
        coverage = (await db.scalars(
            select(IntelligenceCoverage).where(
                IntelligenceCoverage.user_id == OWNER
            )
        )).all()
        assert coverage and coverage[0].state == "success"
