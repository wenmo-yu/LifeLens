"""Third audit T31: personal source authorization and Agent run consistency.

B301: a run submitted with a personal selection but no matching preview
fingerprint must be rejected; an orphan fingerprint without a selection must
be rejected too. The ordinary no-selection path stays compatible.
"""

from uuid import uuid4

import pytest
from sqlalchemy import select
from test_integrated_remediation import concurrent_sessions  # noqa: F401

from app.models.run import RunEvent
from app.runtime.agent import personal_tools, store
from app.schemas.personal_profile import ClaimDraft
from app.schemas.personal_record import RecordInput
from app.services import personal_profile, personal_record


@pytest.mark.asyncio
async def test_selection_without_fingerprint_is_rejected(session_factory):
    """Z01: preview-then-send is a server-side contract, not just a UI hint."""
    owner = "third-audit-b301-owner"
    async with session_factory.begin() as db:
        session = await store.create_session(db, user_id=owner, title="B301")
        record = await personal_record.create_record(
            db, owner, str(uuid4()), RecordInput(body="已预览的合成记录"),
        )
        selected = {"record_ids": [str(record.id)]}
        common = {"user_id": owner, "session_id": session.id, "token_id": None}
        with pytest.raises(store.AgentConflict):
            await store.submit_turn(
                db, **common, text="未带指纹", request_key=str(uuid4()),
                personal_selection=selected, personal_fingerprint=None,
            )


@pytest.mark.asyncio
async def test_orphan_fingerprint_without_selection_is_rejected(session_factory):
    """Z01: an isolated fingerprint with no selection must not be accepted."""
    owner = "third-audit-b301-orphan"
    async with session_factory.begin() as db:
        session = await store.create_session(db, user_id=owner, title="B301-orphan")
        common = {"user_id": owner, "session_id": session.id, "token_id": None}
        with pytest.raises(store.AgentConflict):
            await store.submit_turn(
                db, **common, text="孤立指纹", request_key=str(uuid4()),
                personal_selection=None, personal_fingerprint="a" * 64,
            )


@pytest.mark.asyncio
async def test_idempotent_retry_with_fingerprint_returns_same_run(session_factory):
    """Z03: a retry after a lost response returns the original run, no resend."""
    owner = "third-audit-b301-retry"
    async with session_factory.begin() as db:
        session = await store.create_session(db, user_id=owner, title="B301-retry")
        record = await personal_record.create_record(
            db, owner, str(uuid4()), RecordInput(body="幂等合成记录"),
        )
        selected = {"record_ids": [str(record.id)]}
        fingerprint = await personal_tools.selection_fingerprint(db, owner, selected)
        common = {"user_id": owner, "session_id": session.id, "token_id": None}
        key = str(uuid4())
        first, created = await store.submit_turn(
            db, **common, text="发送一次", request_key=key,
            personal_selection=selected, personal_fingerprint=fingerprint,
        )
        assert created
        second, created_again = await store.submit_turn(
            db, **common, text="发送一次", request_key=key,
            personal_selection=selected, personal_fingerprint=fingerprint,
        )
        assert not created_again
        assert second.id == first.id


@pytest.mark.asyncio
async def test_ordinary_turn_without_selection_stays_compatible(session_factory):
    """Z01: the ordinary no-personal-source path must not regress."""
    owner = "third-audit-b301-plain"
    async with session_factory.begin() as db:
        session = await store.create_session(db, user_id=owner, title="B301-plain")
        run, created = await store.submit_turn(
            db, user_id=owner, session_id=session.id, token_id=None,
            text="普通问题", request_key=str(uuid4()),
        )
        assert created and run.payload.get("personal_snapshot") is None


async def test_fingerprint_binds_owner_and_purpose_with_identical_ledger(session_factory):
    async with session_factory.begin() as db:
        selected = {"ledger_week": "2026-12-07"}
        original = await personal_tools.preview_selection(db, "owner", selected)
        other_owner = await personal_tools.preview_selection(db, "other", selected)
        other_purpose = await personal_tools.preview_selection(
            db, "owner", {**selected, "purpose": "planning"},
        )
        assert original["snapshot"] == other_owner["snapshot"] == other_purpose["snapshot"]
        assert len({item["fingerprint"] for item in (original, other_owner, other_purpose)}) == 3


async def test_revoked_then_regranted_claim_cannot_settle_or_replay_draft(concurrent_sessions):  # noqa: F811
    owner = "final-commit-owner"
    async with concurrent_sessions.begin() as db:
        session = await store.create_session(db, user_id=owner, title="受控会话")
        claim = await personal_profile.create_claim(db, owner, ClaimDraft(
            subject_key="reflection.note", kind="reflection", value={"text": "合成资料"},
            allowed_purposes=["self"], source_refs=["manual:profile"],
        ), approved=True)
        selection = {"claim_ids": [claim.id], "claim_versions": {claim.id: claim.revision}}
        fingerprint = await personal_tools.selection_fingerprint(db, owner, selection)
        run, _ = await store.submit_turn(
            db, user_id=owner, session_id=session.id, token_id=None, text="已预览",
            request_key=str(uuid4()), personal_selection=selection,
            personal_fingerprint=fingerprint,
        )
    async with concurrent_sessions.begin() as db:
        running = await store.claim_agent_run(db, owner="synthetic-scheduler", max_running=1)
        assert running is not None and running.run_id == run.id
        generation = await store.bind_generation(db, claim=running)
        await store.acknowledge(db, claim=running, generation=generation, slot_id="test")
        await store.append_event(db, claim=running, generation=generation,
                                 kind="message.delta", data={"text": "部分私密草稿"})
    async with concurrent_sessions.begin() as db:
        updated = await personal_profile.update_claim_use(
            db, owner, claim.id, claim.entity_revision, allowed_purposes=[],
        )
        await personal_profile.update_claim_use(
            db, owner, claim.id, updated.entity_revision, allowed_purposes=["self"],
        )
    async with concurrent_sessions.begin() as db:
        settled = await store.settle(
            db, claim=running, generation=generation, stop_reason="completed",
            text="已过期的私密回答", usage={"input_tokens": 40},
        )
        assert (settled.status, settled.error_code) == ("failed", "personal_selection_changed")
        assert settled.result["message"] == ""
        assert settled.result["usage"] == {"input_tokens": 40}
        messages = await store.read_messages(db, user_id=owner, session_id=session.id)
        assert not any(item.role == "assistant" for item in messages)
        events = await db.scalars(select(RunEvent).where(RunEvent.run_id == run.id))
        assert not any(event.event_type == "message.delta" for event in events)
