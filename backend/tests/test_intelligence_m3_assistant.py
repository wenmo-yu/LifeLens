"""M3 §9.1: question-driven local recall and an exact, re-checkable ContextManifest."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.runtime.agent import personal_tools
from app.services import personal_dependency as dependency
from app.services.intelligence import context as assistant_context

pytestmark = pytest.mark.asyncio
OWNER = "m3-assistant-owner"


async def _seed_claim(
    db, text: str, *, purposes=None, valid_to=None, supersedes=None,
    subject_key="custom.m3.learning",
):
    claim_id = str(uuid4())
    now = datetime.now(UTC)
    db.add(PersonalClaim(
        id=claim_id, user_id=OWNER, request_key=str(uuid4()),
        subject_key=subject_key, kind="preference",
        privacy_scope="personal", allowed_purposes=purposes or ["self", "planning"],
        revision=1, created_at=now,
    ))
    version = PersonalClaimVersion(
        claim_id=claim_id, revision=1, user_id=OWNER,
        subject_key=subject_key, value={"text": text},
        valid_from=None, valid_to=valid_to, date_precision="day",
        known_from=now, known_to=None, recorded_at=now,
        approval_status="confirmed", source_refs=[f"record:{claim_id}:1"],
        supersedes_id=supersedes, context_excerpt=text,
    )
    db.add(version)
    await db.flush()
    return claim_id


def _selection(claim_id: str, *, budget: int = 4000) -> dict:
    return {
        "purpose": "self", "claim_ids": [claim_id],
        "claim_versions": {claim_id: 1}, "budget": budget,
    }


async def test_recommendation_is_balanced_and_bounded(session_factory):
    async with session_factory() as db:
        old = await _seed_claim(db, "我更喜欢上午学习。")
        new = await _seed_claim(
            db, "工作日晚上学习更合适。", supersedes=old,
            subject_key="custom.m3.learning_evening",
        )
        result = await assistant_context.recommend(
            db, OWNER, query="学习时间", purpose="self", limit=12,
        )
        assert result["is_semantic_synthesis"] is False
        assert any(item["id"] == old and item["counter_evidence"] for item in result["candidates"])
        assert any(item["id"] == new for item in result["candidates"])
        suggested = result["suggested_selection"]
        assert set(suggested["claim_ids"]) == {old, new}
        assert suggested["claim_versions"] == {old: 1, new: 1}
        assert len(result["candidates"]) <= 12
        assert all(item["source_refs"] for item in result["candidates"])


async def test_recommendation_excludes_invalid_dependency_and_wrong_purpose(session_factory):
    async with session_factory() as db:
        identifier = await _seed_claim(db, "我更喜欢早上阅读。", purposes=["self"])
        await dependency.register(
            db, OWNER, "record", "source-1", 1, "claim", identifier, 1, "source_support",
        )
        await dependency.invalidate(db, OWNER, "record", "source-1", "test_removed")
        result = await assistant_context.recommend(db, OWNER, query="阅读")
        assert identifier not in {item["id"] for item in result["candidates"]}
        with pytest.raises(ValueError):
            await assistant_context.recommend(db, OWNER, query="阅读", purpose="export")


async def test_manifest_is_exact_and_reenforced_before_use(session_factory):
    async with session_factory() as db:
        identifier = await _seed_claim(db, "我更喜欢上午学习。")
        selection = _selection(identifier)
        frozen = await personal_tools.preview_selection(db, OWNER, selection)
        assert frozen["manifest"]["version"] == "context-manifest-1"
        assert frozen["manifest"]["budget"] == 4000
        assert frozen["manifest"]["refs"][0]["version"] == "1"
        current = await personal_tools.assert_current_manifest(
            db, OWNER, selection, frozen["fingerprint"],
        )
        assert current["fingerprint"] == frozen["fingerprint"]
        with pytest.raises(ValueError, match="重新预览"):
            await personal_tools.assert_current_manifest(
                db, OWNER, _selection(identifier, budget=5000), frozen["fingerprint"],
            )
