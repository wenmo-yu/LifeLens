"""M3 §9.4: review feedback opens a revisable candidate and a separate change view."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from app.schemas.intelligence import ReviewFeedbackIn
from app.schemas.personal_reflection import ReviewInput
from app.services import personal_reflection as reflection
from app.services.intelligence import reflection_loop
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio
OWNER = "m3-reflection-owner"


async def test_feedback_creates_revisable_candidate_and_change_summary(session_factory):
    async with session_factory() as db:
        review = await reflection.create_review(db, OWNER, ReviewInput(
            request_key=uuid4(), period_type="week", period_start=date(2026, 12, 7),
            findings="尝试在晚上学习。", status="confirmed",
        ))
        reason = "工作日晚上安排一小时学习更适合我现在的情况。"
        payload = ReviewFeedbackIn(
            request_key=uuid4(), review_id=review.id, target_key="observation-1",
            verdict="useful", reason=reason,
        )
        result = await reflection_loop.record_feedback(db, OWNER, payload)
        assert result["replayed"] is False
        assert result["finding"]["status"] == "needs_review"
        assert result["feedback"]["source_ref"].startswith("review_feedback:")

        span_end = len(reason)
        resolved = await refs.resolve(db, OWNER, {
            "kind": "review_feedback",
            "source_id": result["feedback"]["feedback_id"],
            "source_version": "1", "span_start": 0, "span_end": span_end,
            "span_hash": refs.span_hash(reason, 0, span_end), "subject": "self",
        })
        assert resolved["quote"] == reason

        replay = await reflection_loop.record_feedback(db, OWNER, payload)
        assert replay["replayed"] is True
        assert replay["feedback"]["id"] == result["feedback"]["id"]

        summary = await reflection_loop.change_summary(db, OWNER, review_id=review.id)
        assert summary["is_semantic_synthesis"] is False
        assert any(item["reason"] == reason for item in summary["user_feedback"])
        assert all(item.get("is_fact") is True for item in summary["actual_logs"])
