"""Round-24 R12: adopted action wording is bound to the server receipt."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models.personal_planning import PersonalDecisionModelTask
from app.services.intelligence import action_drafts

pytestmark = pytest.mark.asyncio
OWNER = "round24-adopted-text"
FP = "d" * 64
ACTIONS = [
    {
        "title": "每周三做一次复盘", "expected_outcome": "形成三条可核对的结论",
        "planned_minutes": 30, "goal_ids": ["g1"], "due_date": None,
    }
]


async def _task(db) -> PersonalDecisionModelTask:
    identifier = str(uuid4())
    digest = action_drafts.action_text_digest(ACTIONS, option=0)
    task = PersonalDecisionModelTask(
        id=identifier, user_id=OWNER, actor_token_id="t1",
        decision_id=str(uuid4()), decision_revision=1, fingerprint=FP,
        authorization={
            "fingerprint": FP,
            "generation_receipt": {
                "verified": True, "source": "server_task",
                "task_id": identifier, "operation": "personal.advice",
                "fingerprint": FP,
                "evidence_refs": [{"kind": "record", "source_id": "r1", "source_version": "1"}],
                "suggestion_revision": 2, "option": 0,
                "action_text_digest": digest,
            },
        },
        status="completed", expires_at=datetime.now(UTC) + timedelta(hours=1),
        created_at=datetime.now(UTC), operation="personal.advice",
    )
    db.add(task)
    await db.flush()
    return task


async def test_verbatim_text_is_verified(session_factory):
    async with session_factory() as db:
        task = await _task(db)
        receipt = {"task_id": task.id, "manifest_fingerprint": FP, "option": 0}
        result = await action_drafts.verify_generation_receipt(
            db, OWNER, receipt, manifest_fingerprint=FP, manifest_refs=[],
            adopted_actions=ACTIONS, option=0,
        )
        assert result is not None
        assert result["text_verified"] is True
        assert result["user_edited"] is False
        assert result["adopted_text_digest"] == result["server_text_digest"]


async def test_edited_text_is_marked_not_rewritten_as_model_wording(session_factory):
    async with session_factory() as db:
        task = await _task(db)
        receipt = {"task_id": task.id, "manifest_fingerprint": FP, "option": 0}
        edited = [{**ACTIONS[0], "title": "我改成了每天复盘"}]
        result = await action_drafts.verify_generation_receipt(
            db, OWNER, receipt, manifest_fingerprint=FP, manifest_refs=[],
            adopted_actions=edited, option=0,
        )
        assert result is not None
        assert result["text_verified"] is False
        assert result["user_edited"] is True
        assert result["adopted_text_digest"] != result["server_text_digest"]


async def test_missing_server_digest_is_not_model_proof(session_factory):
    async with session_factory() as db:
        task = await _task(db)
        persisted = task.authorization["generation_receipt"]
        del persisted["action_text_digest"]
        task.authorization = {**task.authorization, "generation_receipt": persisted}
        await db.flush()
        result = await action_drafts.verify_generation_receipt(
            db, OWNER, {"task_id": task.id, "manifest_fingerprint": FP},
            manifest_fingerprint=FP, manifest_refs=[],
            adopted_actions=ACTIONS, option=0,
        )
        assert result is not None
        assert result["text_verified"] is False
        assert result["user_edited"] is False
