"""Round-21 R12: client-supplied suggestion revisions are never trusted."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models.personal_planning import PersonalDecisionModelTask
from app.services.intelligence import action_drafts

pytestmark = pytest.mark.asyncio
OWNER = "round21-receipt-owner"
FP = "c" * 64


async def _task(db) -> PersonalDecisionModelTask:
    identifier = str(uuid4())
    task = PersonalDecisionModelTask(
        user_id=OWNER, id=identifier, actor_token_id="t1",
        decision_id=str(uuid4()), decision_revision=1, fingerprint=FP,
        authorization={
            "fingerprint": FP,
            "generation_receipt": {
                "verified": True, "source": "server_task",
                "task_id": identifier, "operation": "personal.advice",
                "fingerprint": FP,
                "evidence_refs": [{"kind": "record", "source_id": "r1", "source_version": "1"}],
            },
        },
        status="completed", expires_at=datetime.now(UTC) + timedelta(hours=1),
        created_at=datetime.now(UTC), operation="personal.advice",
    )
    db.add(task)
    await db.flush()
    return task


async def test_client_invented_revision_is_rejected(session_factory):
    async with session_factory() as db:
        task = await _task(db)
        receipt = {"task_id": task.id, "manifest_fingerprint": FP}
        accepted = await action_drafts.verify_generation_receipt(
            db, OWNER, receipt, manifest_fingerprint=FP, manifest_refs=[],
        )
        assert accepted is not None
        assert accepted["verified"] is True
        assert accepted["suggestion_revision"] is None
        assert accepted["revision_verified"] is False

        with pytest.raises(action_drafts.ActionAdoptionError, match="无法由服务端证明"):
            await action_drafts.verify_generation_receipt(
                db, OWNER, {**receipt, "suggestion_revision": 7},
                manifest_fingerprint=FP, manifest_refs=[],
            )
