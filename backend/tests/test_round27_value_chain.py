"""Round-27: W07 factual-correction value-chain regression."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.schemas.personal_record import RecordUpdate
from app.services import personal_record as records

pytestmark = pytest.mark.asyncio
OWNER = "round27-value-chain"


async def test_w07_factual_correction_keeps_history_and_flags_derivatives(session_factory):
    async with session_factory() as db:
        record_id = str(uuid4())
        text = "我原来每周学习三次。"
        db.add(PersonalRecord(
            id=record_id, user_id=OWNER, request_key=str(uuid4()),
            revision=1, recorded_at=datetime.now(UTC),
        ))
        db.add(PersonalRecordVersion(
            record_id=record_id, revision=1, body=text,
            event_date=date(2026, 9, 8), source_note="self_note",
        ))
        claim_id = str(uuid4())
        db.add(PersonalClaim(
            id=claim_id, user_id=OWNER, request_key=str(uuid4()),
            subject_key=f"custom.w07.{uuid4()}", kind="self_report",
            privacy_scope="personal", allowed_purposes=["self"],
            revision=1, created_at=datetime.now(UTC),
        ))
        claim_version = PersonalClaimVersion(
            claim_id=claim_id, revision=1, user_id=OWNER,
            subject_key=f"custom.w07.{uuid4()}", value={"text": "每周学习三次"},
            date_precision="unknown", known_from=datetime.now(UTC), known_to=None,
            recorded_at=datetime.now(UTC), approval_status="confirmed",
            source_refs=[f"record:{record_id}:1"], context_excerpt="每周学习三次",
            provenance="model_derived",
        )
        db.add(claim_version)
        await db.flush()

        updated = await records.edit_record(db, OWNER, record_id, RecordUpdate(
            revision=1, body="我后来改为每周学习两次。",
            event_date=date(2026, 9, 8), source_note="self_note",
            material_subject="self", correction=True,
        ))
        assert updated.revision == 2
        versions = (await db.scalars(
            select(PersonalRecordVersion).where(
                PersonalRecordVersion.record_id == record_id
            ).order_by(PersonalRecordVersion.revision)
        )).all()
        assert [item.body for item in versions] == [text, "我后来改为每周学习两次。"]

        fragments = (await db.scalars(
            select(PersonalClaimVersion).where(
                PersonalClaimVersion.claim_id == claim_version.claim_id
            ).order_by(PersonalClaimVersion.revision)
        )).all()
        assert len(fragments) == 2
        assert fragments[0].known_to is not None
        assert fragments[1].approval_status == "proposed"
        assert fragments[1].source_refs == [f"record:{record_id}:1"]
