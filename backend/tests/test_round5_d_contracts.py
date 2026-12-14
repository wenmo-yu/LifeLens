"""Round-5 (work package D) regressions: real outbound contract, masked
citation, real budget ceilings and exhaustive parent aggregation."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.intelligence_job import IntelligenceJob, IntelligenceUnit
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services.intelligence import analysis, extraction, outbound, tokens, worker
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio
OWNER = "round5-d-owner"


def _target(model: str = "d-model") -> dict:
    return {
        "provider": "local", "model": model,
        "endpoint": "http://127.0.0.1:9/v1/chat/completions",
        "max_output_tokens": 512,
    }


async def _seed(db, text: str, group: str = "g", input_id: str = "m01") -> dict:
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
        "input_id": input_id,
    }


class Factory:
    def __init__(self, session_factory):
        self.session_factory = session_factory

    @asynccontextmanager
    async def begin(self):
        async with self.session_factory() as db:
            async with db.begin():
                yield db


async def test_outbound_digest_binds_the_complete_contract():
    items = [{"input_id": "a", "role": "support", "text": "原文"}]
    base = dict(operation="extract", prompt_version="p", schema_version="s",
                pipeline_version="pl", recipient="r" * 64, input_upper_bound=10,
                output_upper_bound=20)
    first = outbound.render("提示", items, schema={"type": "object"}, **base)
    # The visible evidence view is unchanged by prompt/version/recipient changes.
    changed_prompt = outbound.render("另一个提示", items, schema={"type": "object"}, **base)
    changed_recipient = outbound.render(
        "提示", items, schema={"type": "object"}, **{**base, "recipient": "x" * 64}
    )
    changed_bounds = outbound.render(
        "提示", items, schema={"type": "object"}, **{**base, "output_upper_bound": 21}
    )
    assert (
        first.evidence_digest
        == changed_prompt.evidence_digest
        == changed_recipient.evidence_digest
    )
    assert len({
        first.outbound_digest,
        changed_prompt.outbound_digest,
        changed_recipient.outbound_digest,
        changed_bounds.outbound_digest,
    }) == 4


async def test_validate_rejects_quote_overlapping_mask_and_maps_visible_text(session_factory):
    async with session_factory.begin() as db:
        text = "我的邮箱 test@example.com 用于工作沟通。"
        ref = await _seed(db, text)
        rendered = outbound.render(
            "p", [{"input_id": "m01", "text": text}], schema={"type": "object"},
        )
        shown = rendered.items[0]["text"]
        assert "test@example.com" not in shown and "[已遮盖]" in shown
        # A quote that guesses the masked e-mail is refused even though it exists
        # in the original body.
        with pytest.raises(extraction.ExtractionError):
            await extraction.validate(
                db, OWNER,
                {"candidates": [{"input_id": "m01", "quote": "test@example.com"}]},
                [{**ref}], redaction_map=rendered.redaction_map,
                shown_by_id={"m01": shown},
            )
        # Visible text after the mask maps back to the correct source offsets.
        ok = await extraction.validate(
            db, OWNER,
            {"candidates": [{"input_id": "m01", "quote": "用于工作沟通"}]},
            [{**ref}], redaction_map=rendered.redaction_map,
            shown_by_id={"m01": shown},
        )
        candidate = ok.candidates[0]
        assert text[candidate.ref["span_start"]:candidate.ref["span_end"]] == "用于工作沟通"


async def test_preview_exposes_masked_view_and_freezes_real_ceiling(session_factory):
    async with session_factory.begin() as db:
        ref = await _seed(db, "联系方式 test@example.com 也可以短信。")
        result = await analysis.preview(
            db, OWNER, refs=[ref], level="L1", target=_target(), budget=4000,
        )
        segment = result["segments"][0]
        assert segment["status"] == "selected"
        assert "test@example.com" not in segment["shown"][0]["text"]
        assert segment["evidence_digest"] and segment["outbound_digest"]
        assert segment["output_upper_bound"] <= 512
        assert segment["reserve_upper_bound"] <= 4000
        job = await analysis.authorize(
            db, OWNER, request_key=str(uuid4()), preview_data=result,
        )
        unit = await db.scalar(
            select(IntelligenceUnit).where(IntelligenceUnit.job_id == job["id"])
        )
        assert unit.outbound_digest == segment["outbound_digest"]
        assert unit.evidence_digest == segment["evidence_digest"]
        assert unit.reserve_upper_bound == segment["reserve_upper_bound"]
        # The budget helper is an upper bound, never a claim of exact tokens.
        assert tokens.estimate_text_tokens("中文") >= 2


async def test_unit_without_frozen_contract_is_not_dispatched(session_factory):
    async with session_factory.begin() as db:
        now = datetime.now(UTC)
        job = IntelligenceJob(
            id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
            fingerprint="a" * 64, authorization_fingerprint="a" * 64, manifest_hash="a",
            level="L1", purpose="self", budget=4000, deletion_epoch=0,
            target_fingerprint="t", target_snapshot={}, execution_state="queued",
            review_state="none", billing_state="available", revision=1, created_at=now,
        )
        db.add(job)
        await db.flush()
        db.add(IntelligenceUnit(
            id=str(uuid4()), job_id=job.id, user_id=OWNER, position=0,
            target_refs=[], context_refs=[], context_hash="h", coverage_key="k",
            reserve_estimate=100, status="queued", fence="", created_at=now,
        ))
        await db.flush()
        assert await worker._claim(db) is None
        unit = await db.scalar(
            select(IntelligenceUnit).where(IntelligenceUnit.job_id == job.id)
        )
        assert unit.status == "needs_reauthorize"
        refreshed = await db.get(IntelligenceJob, job.id, populate_existing=True)
        assert refreshed.execution_state == "needs_reauthorize"


async def test_parent_aggregation_never_defaults_to_completed():
    def unit(status: str):
        return type("U", (), {"status": status})()

    assert worker._aggregate_job_state([]) == "failed"
    assert worker._aggregate_job_state([unit("completed"), unit("cancelled")]) == "partial_failed"
    assert worker._aggregate_job_state([unit("completed"), unit("failed")]) == (
        "completed_with_exceptions"
    )
    assert worker._aggregate_job_state([unit("queued"), unit("failed")]) == "running"
