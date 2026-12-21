"""Round-26: M11/M12/M16 task and extraction combination regressions."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.schemas.personal_evidence import EvidenceRef, EvidenceUse
from app.services import personal_evidence_policy as policy
from app.services.intelligence import analysis, extraction, source_refs, worker

pytestmark = pytest.mark.asyncio
OWNER = "round26-execution-matrix"


async def _record(db, text: str, *, subject: str = "self") -> dict:
    rid = str(uuid4())
    db.add(PersonalRecord(
        id=rid, user_id=OWNER, request_key=str(uuid4()), revision=1,
        recorded_at=datetime.now(UTC),
    ))
    db.add(PersonalRecordVersion(
        record_id=rid, revision=1, body=text,
        event_date=date(2026, 9, 8), source_note="self_note",
        material_subject=subject,
    ))
    await db.flush()
    return {
        "kind": "record", "source_id": rid, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": source_refs.span_hash(text, 0, len(text)),
        "subject": subject, "role": "support", "input_id": "m26",
    }


def _target() -> dict:
    return {
        "provider": "local", "model": "m26-test-model",
        "endpoint": "http://127.0.0.1:9/v1/chat/completions",
        "max_output_tokens": 512,
    }


async def test_m11_third_party_text_never_enters_model_context(session_factory):
    async with session_factory() as db:
        record = await _record(db, "这是别人的私人陈述。", subject="other")
        gate = await policy.resolve_ref(
            db, OWNER,
            EvidenceRef(
                kind="record", source_id=record["source_id"], source_version="1",
                span_start=0, span_end=record["span_end"],
                subject="other",
            ),
            EvidenceUse(
                action="model_context", purpose="self", recipient_fingerprint="m26",
            ),
        )
        assert gate["allowed"] is False and gate["reason_code"] == "subject_other"
        assert gate["excerpt"] == ""


@pytest.mark.parametrize(
    ("text", "category", "modality"),
    [
        ("我想以后每天读书。", "intention", "wish"),
        ("我不再相信这个结论。", "reflection", "negation"),
        ("如果时间允许，我会参加。", "intention", "conditional"),
    ],
)
async def test_m12_modality_and_category_survive_validation(
    session_factory, text, category, modality,
):
    async with session_factory() as db:
        ref = await _record(db, text)
        result = await extraction.validate(
            db, OWNER,
            {
                "candidates": [{
                    "input_id": "m26", "quote": text,
                    "category": category, "modality": modality,
                    "statement": text,
                }],
                "abstentions": [],
            },
            [ref], level="L2",
        )
        assert result.effect == "success"
        candidate = result.candidates[0]
        assert candidate.category == category
        assert candidate.modality == modality
        assert candidate.ref["span_start"] == 0
        assert candidate.ref["span_end"] == len(text)


async def test_m16_second_worker_cannot_claim_a_leased_unit(session_factory, monkeypatch):
    from app.core.config import get_settings

    with monkeypatch.context() as env:
        env.setenv("AI_PROVIDER", "local")
        env.setenv("AI_BASE_URL", "http://127.0.0.1:9/v1")
        env.setenv("AI_MODEL", "m26-test-model")
        get_settings.cache_clear()
        async with session_factory() as db:
            ref = await _record(db, "并发领取反例的原文。")
            preview = await analysis.preview(
                db, OWNER, refs=[ref], level="L1", target=_target(), budget=4000,
            )
            created = await analysis.authorize(
                db, OWNER, request_key=str(uuid4()), preview_data=preview,
            )
            await db.commit()
            assert created["execution_state"] == "queued"

        # Sequential workers are deterministic off-CI and still exercise the
        # real CAS: once the first lease exists, the second worker sees no
        # queued unit and must not create a second attempt.
        async with session_factory() as first:
            claim = await worker._claim(first)
            await first.commit()
            assert claim is not None and claim["job_id"] == created["id"]
        async with session_factory() as second:
            assert await worker._claim(second) is None
            await second.commit()

        async with session_factory() as db:
            units = (await db.scalars(
                select(worker.IntelligenceUnit).where(
                    worker.IntelligenceUnit.job_id == created["id"]
                )
            )).all()
            attempts = (await db.scalars(
                select(worker.IntelligenceAttempt).where(
                    worker.IntelligenceAttempt.job_id == created["id"]
                )
            )).all()
            assert len(units) == 1 and units[0].status == "leased"
            assert len(attempts) == 1
            assert attempts[0].billing_state == "held"
    get_settings.cache_clear()
