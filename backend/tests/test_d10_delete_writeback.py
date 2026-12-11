"""D10: an in-flight worker holding a pre-deletion epoch cannot write back.

The account-deletion generation fence must hold even when a worker kept a
valid capability/lease and an already-approved draft: once 注销 bumps the
DELETION and DELETED_ACCOUNT scopes, every write-back path that carries the old
deletion epoch is rejected and no derived body survives.
"""

from uuid import uuid4

import pytest

from app.core.config import Settings
from app.models.evidence import Evidence
from app.models.run import AgentRun
from app.runtime.store import (
    DELETION,
    INPUT,
    StaleInput,
    check_write_scope,
    read_scope,
    scope,
)
from app.security import Principal
from app.services.career_documents import DocumentWrite, save_document
from app.services.privacy import delete_user_account

OWNER = "d10-delete-writeback"


async def test_inflight_worker_writeback_is_blocked_after_account_deletion(
    session_factory, monkeypatch,
):
    settings = Settings(checkpoint_backend="memory", retrieval_backend="local")
    monkeypatch.setattr("app.services.privacy.get_settings", lambda: settings)

    async def no_collections(_session):
        return ()

    monkeypatch.setattr("app.services.privacy.cleanup_collections", no_collections)

    # An in-flight worker captured the current deletion/input generations.
    async with session_factory.begin() as db:
        input_epoch = await scope(db, OWNER, INPUT)
        deletion_epoch = await scope(db, OWNER, DELETION)
        run = AgentRun(
            user_id=OWNER,
            operation="agent_turn",
            executor_kind="agent",
            request_key="d10:inflight",
            request_hash="0" * 64,
            status="running",
            lease_owner="worker-1",
            lease_until=9_999_999_999,
            input_epoch=input_epoch,
        )
        db.add(run)
        body = Evidence(
            user_id=OWNER,
            source_type="text",
            source_name="d10-private",
            content="D10 私有正文标记：注销后必须清除",
        )
        db.add(body)
        await db.flush()
        evidence_id = body.id

    # 注销 bumps both scopes and purges account-owned rows.
    async with session_factory() as db:
        receipt = await delete_user_account(db, principal=Principal(OWNER, None, ("*",)))
        await db.commit()

    assert receipt["deleted"] is True
    assert receipt["deleted_counts"]["evidence"] >= 1

    async with session_factory() as db:
        assert await read_scope(db, OWNER, DELETION) > deletion_epoch
        assert await db.get(Evidence, evidence_id) is None
        assert await db.get(AgentRun, run.id) is None

    # The stale worker still holds its old epoch and an approved draft. Every
    # write-back path carrying that epoch must fail; no new body may be stored.
    payload = DocumentWrite(
        input={"kind": "personal_bio", "purpose": "D10 写回", "polish": False},
        content={"title": "D10 写回", "sections": [{"heading": "h", "lines": []}]},
        dossier_revision=1,
        deletion_epoch=deletion_epoch,
        save_key=uuid4(),
    )
    async with session_factory.begin() as db:
        with pytest.raises(StaleInput, match="deleted"):
            await save_document(db, OWNER, payload)

    async with session_factory.begin() as db:
        with pytest.raises(StaleInput, match="deleted"):
            await check_write_scope(db, OWNER, expected_deletion=deletion_epoch)
