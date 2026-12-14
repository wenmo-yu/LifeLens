"""Round-6 regressions: unified evidence policy for model egress (K21), real
Agent manifest versions (K22) and request_key replay truthfulness (K28)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_dependency import PersonalDependency
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.schemas.personal_planning import GoalInput, GoalUpdate
from app.services import personal_planning as planning
from app.services.intelligence import analysis
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio
OWNER = "round6-contract-owner"


def _target() -> dict:
    return {
        "provider": "local", "model": "r6-model",
        "endpoint": "http://127.0.0.1:9/v1/chat/completions",
        "max_output_tokens": 512,
    }


async def _seed_record(db, text: str = "我更喜欢上午整理结构。") -> dict:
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
        "subject": "self", "role": "support", "group_key": "g", "input_id": "m01",
    }


async def test_preview_routes_refs_through_single_evidence_policy(session_factory, monkeypatch):
    async with session_factory.begin() as db:
        ref = await _seed_record(db)
        ok = await analysis.preview(db, OWNER, refs=[ref], level="L1", target=_target())
        assert ok["fingerprint"]

        async def denied(*_args, **_kwargs):
            return {"allowed": False, "reason_code": "purpose_not_allowed"}

        monkeypatch.setattr(
            "app.services.personal_evidence_policy.gate_model_evidence", denied,
        )
        with pytest.raises(analysis.AnalysisError, match="purpose_not_allowed"):
            await analysis.preview(db, OWNER, refs=[ref], level="L1", target=_target())


async def test_request_key_replay_must_match_authorization(session_factory):
    async with session_factory.begin() as db:
        ref = await _seed_record(db)
        preview_a = await analysis.preview(db, OWNER, refs=[ref], level="L1", target=_target())
        preview_b = await analysis.preview(
            db, OWNER, refs=[ref], level="L1", target=_target(), budget=1000,
        )
        key = str(uuid4())
        job = await analysis.authorize(
            db, OWNER, request_key=key, preview_data=preview_a,
        )
        # Same key, same authorisation: true replay.
        replay = await analysis.authorize(
            db, OWNER, request_key=key, preview_data=preview_a,
        )
        assert replay["id"] == job["id"]
        # Same key, different budget/fingerprint: never return the old job.
        with pytest.raises(analysis.AnalysisError, match="请求键"):
            await analysis.authorize(
                db, OWNER, request_key=key, preview_data=preview_b,
            )


async def test_goal_edit_retires_edges_bound_to_the_old_revision(session_factory):
    async with session_factory.begin() as db:
        goal = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="目标", domain="personal",
            priority=1, status="active",
        ))
        await dependency_register(db, "goal", goal.id, str(goal.revision), "p1")
        updated = await planning.update_goal(db, OWNER, goal.id, GoalUpdate(
            revision=goal.revision, title="目标（调整）",
        ))
        assert updated.revision == goal.revision + 1
        rows = (await db.scalars(
            select(PersonalDependency).where(
                PersonalDependency.owner_id == OWNER,
                PersonalDependency.parent_kind == "goal",
                PersonalDependency.parent_id == goal.id,
            )
        )).all()
        assert rows and all(row.state == "invalidated" for row in rows)


async def dependency_register(db, kind: str, identifier: str, version: str, child: str):
    from app.services import personal_dependency as dependency

    await dependency.register(
        db, OWNER, kind, identifier, version, "plan", child, "1", "analysis_input",
    )


async def test_agent_manifest_refs_carry_real_snapshot_versions(session_factory):
    from app.runtime.agent import personal_tools

    async with session_factory.begin() as db:
        ref = await _seed_record(db)
        goal = await planning.create_goal(db, OWNER, GoalInput(
            request_key=uuid4(), title="目标", domain="personal",
            priority=1, status="active",
        ))
        selection = {
            "record_ids": [ref["source_id"]], "goal_ids": [goal.id], "purpose": "self",
        }
        preview = await personal_tools.preview_selection(db, OWNER, selection)
        versions = {
            (item["kind"], item["id"]): item["version"]
            for item in preview["manifest"]["refs"]
        }
        assert versions[("record", ref["source_id"])] == "1"
        assert versions[("goal", goal.id)] == str(goal.revision)
