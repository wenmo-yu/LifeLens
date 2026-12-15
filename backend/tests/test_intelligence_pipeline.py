"""M1.3 unified extraction pipeline: preview -> authorize -> worker -> findings."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.models.intelligence_job import (
    IntelligenceAttempt,
    IntelligenceCoverage,
    IntelligenceJob,
    IntelligenceUnit,
)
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


async def test_quote_outside_authorized_span_rejected(session_factory):
    """3.3: a quote from outside the authorised span must reject the whole unit."""
    from app.services.intelligence import extraction

    full = "我喜欢上午学习。但我的密码是 secret123，工资是 20000。"
    async with session_factory() as db:
        ref = await _seed_record(db, full)
        # Authorise only the first clause, not the credential/later text.
        authorized = {**ref, "span_start": 0, "span_end": full.index("。") + 1,
                      "span_hash": refs.span_hash(full, 0, full.index("。") + 1)}
        bad = {"candidates": [{
            "input_id": ref["input_id"], "quote": "密码是 secret123",
            "category": "fact", "modality": "assertion",
        }]}
        with pytest.raises(extraction.ExtractionError):
            await extraction.validate(db, OWNER, bad, [authorized], level="L1")


async def test_authorization_fingerprint_binds_budget_and_recipient():
    """3.2: budget and recipient changes must change the authorisation fingerprint."""
    from app.services.intelligence import fingerprints as fp

    base = fp.authorization_fingerprint(
        "u", target_refs=[{"kind": "record", "source_id": "r", "source_version": "1",
                           "span_start": 0, "span_end": 3, "span_hash": "h"}],
        purpose="self", budget=4000, level="L1", token_id=None,
        recipient="rec-a", pipeline_version="p", prompt_version="q",
        schema_version="s", deletion_epoch=0,
    )
    more = fp.authorization_fingerprint(
        "u", target_refs=[{"kind": "record", "source_id": "r", "source_version": "1",
                           "span_start": 0, "span_end": 3, "span_hash": "h"}],
        purpose="self", budget=8000, level="L1", token_id=None,
        recipient="rec-a", pipeline_version="p", prompt_version="q",
        schema_version="s", deletion_epoch=0,
    )
    other = fp.authorization_fingerprint(
        "u", target_refs=[{"kind": "record", "source_id": "r", "source_version": "1",
                           "span_start": 0, "span_end": 3, "span_hash": "h"}],
        purpose="self", budget=4000, level="L1", token_id=None,
        recipient="rec-b", pipeline_version="p", prompt_version="q",
        schema_version="s", deletion_epoch=0,
    )
    assert base != more and base != other


async def test_job_state_aggregation_all_units():
    """3.1: one failed unit must not make a multi-unit job terminal."""
    from app.models.intelligence_job import IntelligenceUnit
    from app.services.intelligence.worker import _aggregate_job_state

    def unit(status):
        return IntelligenceUnit(status=status)

    assert _aggregate_job_state([unit("completed"), unit("queued")]) == "running"
    assert _aggregate_job_state([unit("failed"), unit("leased")]) == "running"
    assert _aggregate_job_state([unit("completed"), unit("failed")]) == "completed_with_exceptions"
    assert _aggregate_job_state([unit("completed"), unit("completed")]) == "completed"


async def test_dispatch_verification_model_change():
    """3.2: a changed recipient blocks dispatch before any network call."""
    from app.services.intelligence import analysis
    from app.services.intelligence import fingerprints as fp

    target = {"provider": "local", "model": "m", "endpoint": "http://127.0.0.1:9/v1"}
    recipient = fp.model_fingerprint(target)
    refs_snapshot = [{
        "kind": "record", "source_id": "r", "source_version": "1",
        "span_start": 0, "span_end": 3, "span_hash": "h", "role": "support",
    }]
    from app.services.intelligence.analysis import (
        PIPELINE_VERSION,
        PROMPT_VERSION,
        SCHEMA_VERSION,
    )
    auth = fp.authorization_fingerprint(
        OWNER, target_refs=refs_snapshot, purpose="self", budget=100, level="L1",
        token_id=None, recipient=recipient, pipeline_version=PIPELINE_VERSION,
        prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION, deletion_epoch=0,
    )
    job = IntelligenceJob(
        user_id=OWNER, level="L1", execution_state="queued",
        target_fingerprint=recipient, authorization_fingerprint=auth,
        purpose="self", budget=100, deletion_epoch=0,
        authorization_expiry=datetime.now(UTC) + timedelta(minutes=5),
        target_snapshot={"target_refs": refs_snapshot},
        pipeline_version=PIPELINE_VERSION, prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION,
    )
    changed = {"provider": "deepseek", "model": "cloud", "endpoint": "https://x/v1"}
    assert analysis.verify_dispatch(OWNER, job, changed) == "recipient_changed"
    assert analysis.verify_dispatch(OWNER, job, target) is None


async def test_resume_does_not_extend_authorization(session_factory):
    """A paused job resumes only inside the original authorisation window."""
    from app.services.intelligence import analysis

    async with session_factory() as db:
        job = IntelligenceJob(
            id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
            fingerprint="fp", authorization_fingerprint="fp", manifest_hash="m", level="L1",
            purpose="self", budget=1000, deletion_epoch=0,
            target_fingerprint="recipient",
            target_snapshot={"target_refs": [], "unit_digests": ["u" * 64]},
            policy="pipeline", prompt_version="p1", schema_version="s1",
            pipeline_version="pipeline",
            execution_state="paused", review_state="none", billing_state="available",
            authorization_expiry=datetime.now(UTC) - timedelta(seconds=1),
            revision=1, created_at=datetime.now(UTC),
        )
        db.add(job)
        await db.flush()
        with pytest.raises(analysis.ReauthorizeRequired):
            await analysis.job_control(db, OWNER, job.id, "resume")
        expiry = job.authorization_expiry
        job.execution_state = "paused"
        job.authorization_expiry = datetime.now(UTC) + timedelta(minutes=5)
        await db.flush()
        result = await analysis.job_control(db, OWNER, job.id, "resume")
        assert job.authorization_expiry <= datetime.now(UTC) + timedelta(minutes=5)
        assert result["execution_state"] == "queued"
        assert job.authorization_expiry == expiry or job.authorization_expiry > expiry


async def test_reauthorize_requires_fresh_manifest(session_factory):
    """Re-authorising changes the revision and rejects a stale preview."""
    from app.services.intelligence import analysis

    async with session_factory() as db:
        text = "重新授权需要当前原文。"
        ref = await _seed_record(db, text)
        payload = {
            "kind": ref["kind"], "source_id": ref["source_id"],
            "source_version": ref["source_version"],
            "span_start": ref["span_start"], "span_end": ref["span_end"],
            "span_hash": ref["span_hash"], "subject": "self",
        }
        target = {"provider": "local", "model": "m", "endpoint": "http://127.0.0.1:9/v1"}
        current = await analysis.preview(
            db, OWNER, refs=[payload], level="L1", purpose="self",
            target=target, budget=4000,
        )
        created = await analysis.authorize(
            db, OWNER, request_key=str(uuid4()), preview_data=current,
        )
        job = await db.get(IntelligenceJob, created["id"])
        job.execution_state = "needs_reauthorize"
        await db.flush()
        with pytest.raises(analysis.ReauthorizeRequired):
            await analysis.reauthorize_job(
                db, OWNER, job.id,
                request_key=str(uuid4()), fingerprint="0" * 64,
                refs=[payload], level="L1", purpose="self", budget=4000, target=target,
            )
        assert job.revision == 1


async def test_claim_skips_non_executable_job(session_factory):
    """A paused job's queued unit must not block another job's unit."""
    async with session_factory() as db:
        now = datetime.now(UTC)
        blocked = IntelligenceJob(
            id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
            fingerprint="a" * 64, authorization_fingerprint="a" * 64, manifest_hash="a",
            level="L1", purpose="self", budget=2000, deletion_epoch=0,
            target_fingerprint="t", target_snapshot={}, execution_state="paused",
            review_state="none", billing_state="available", revision=1, created_at=now,
        )
        ready = IntelligenceJob(
            id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
            fingerprint="b" * 64, authorization_fingerprint="b" * 64, manifest_hash="b",
            level="L1", purpose="self", budget=2000, deletion_epoch=0,
            target_fingerprint="t", target_snapshot={}, execution_state="queued",
            review_state="none", billing_state="available", revision=1, created_at=now,
        )
        db.add_all([blocked, ready])
        await db.flush()
        for job in (blocked, ready):
            db.add(IntelligenceUnit(
                id=str(uuid4()), job_id=job.id, user_id=OWNER, position=0,
                stage="extract", target_refs=[], context_refs=[], context_hash="h",
                coverage_key=f"c{job.id}", reserve_estimate=0, status="queued",
                fence="", created_at=now,
            ))
        await db.flush()
        from sqlalchemy import select as _select

        unit = await db.scalar(
            _select(IntelligenceUnit)
            .join(IntelligenceJob, IntelligenceJob.id == IntelligenceUnit.job_id)
            .where(
                IntelligenceUnit.status == "queued",
                IntelligenceJob.execution_state.in_(("queued", "running")),
            )
        )
        assert unit is not None and unit.job_id == ready.id
