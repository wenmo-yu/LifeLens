"""Third audit T31: personal source authorization and Agent run consistency.

B301: a run submitted with a personal selection but no matching preview
fingerprint must be rejected; an orphan fingerprint without a selection must
be rejected too. The ordinary no-selection path stays compatible.
"""

from uuid import uuid4

import pytest

from app.runtime.agent import personal_tools, store
from app.schemas.personal_record import RecordInput
from app.services import personal_record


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
