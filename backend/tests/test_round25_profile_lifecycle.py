"""Round-25: W09/M24/M25 profile source-lifecycle combination regressions."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_dependency import PersonalDependency
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services import personal_dependency as dependency
from app.services import personal_profile as profile

pytestmark = pytest.mark.asyncio
OWNER = "round25-profile-lifecycle"


async def _record(db, text: str) -> dict:
    rid = str(uuid4())
    db.add(PersonalRecord(
        id=rid, user_id=OWNER, request_key=str(uuid4()), revision=1,
        recorded_at=datetime.now(UTC),
    ))
    db.add(PersonalRecordVersion(
        record_id=rid, revision=1, body=text,
        event_date=date(2026, 9, 8), source_note="self_note",
    ))
    await db.flush()
    return {"id": rid, "ref": f"record:{rid}:1"}


async def _claim(
    db, *, subject: str, refs: list[str], provenance: str,
    text: str = "合成陈述", approved: bool = True,
) -> PersonalClaim:
    claim = PersonalClaim(
        id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
        subject_key=subject, kind="self_report", privacy_scope="personal",
        allowed_purposes=["self", "planning"], revision=1, created_at=datetime.now(UTC),
    )
    db.add(claim)
    db.add(PersonalClaimVersion(
        claim_id=claim.id, revision=1, user_id=OWNER, subject_key=subject,
        value={"text": text}, date_precision="unknown", known_from=datetime.now(UTC),
        known_to=None, recorded_at=datetime.now(UTC),
        approval_status="confirmed" if approved else "proposed",
        source_refs=refs, context_excerpt=text, provenance=provenance,
    ))
    await db.flush()
    return claim


async def _edges(db, claim: PersonalClaim, sources: list[str], revision: int = 1) -> None:
    for source in sources:
        kind, _, rest = source.partition(":")
        source_id, _, version = rest.partition(":")
        await dependency.register(
            db, OWNER, kind, source_id, version,
            "claim", claim.id, revision, "source_support", role="support",
        )


async def _versions(db, claim_id: str) -> list[PersonalClaimVersion]:
    return (await db.scalars(
        select(PersonalClaimVersion).where(
            PersonalClaimVersion.claim_id == claim_id
        ).order_by(PersonalClaimVersion.revision)
    )).all()


async def test_w09_correction_reconfirm_then_privacy_erase(session_factory):
    async with session_factory() as db:
        record = await _record(db, "更正闭环的原文。")
        claim = await _claim(
            db, subject=f"custom.w09.{uuid4()}", refs=[record["ref"]],
            provenance="model_derived",
        )
        await _edges(db, claim, [record["ref"]])

        corrected = await profile.flag_source_claims(db, OWNER, record["ref"])
        assert corrected == 1
        rows = await _versions(db, claim.id)
        proposed = [row for row in rows if row.revision > 1]
        assert len(proposed) == 1 and proposed[0].approval_status == "proposed"
        inherited = await db.scalars(
            select(PersonalDependency).where(
                PersonalDependency.child_kind == "claim",
                PersonalDependency.child_id == claim.id,
                PersonalDependency.child_version == str(proposed[0].revision),
                PersonalDependency.state == "active",
            )
        )
        assert len(inherited.all()) == 1

        reconfirmed = await profile.decide_claim(
            db, OWNER, claim.id, proposed[0].revision, "confirm",
        )
        assert reconfirmed.approval_status == "confirmed"
        assert reconfirmed.provenance == "model_derived"

        result = await profile.erase_source_claim_fragments(
            db, OWNER, [record["ref"]],
        )
        assert result["claim_ids"] == {claim.id}
        assert result["fragments_erased"] >= 3
        assert all(
            row.value == {"text": profile.ERASED_CLAIM}
            for row in await _versions(db, claim.id)
        )


async def test_m24_independent_statement_survives_source_erase(session_factory):
    async with session_factory() as db:
        record = await _record(db, "只作背景关联的原文。")
        derived = await _claim(
            db, subject=f"custom.m24.{uuid4()}", refs=[record["ref"]],
            provenance="model_derived",
        )
        independent = await _claim(
            db, subject=f"custom.m24.manual.{uuid4()}", refs=["manual:profile"],
            provenance="manual_independent", text="我自己独立写下的话",
        )
        result = await profile.erase_source_claim_fragments(
            db, OWNER, [record["ref"]],
        )
        assert result["claim_ids"] == {derived.id}
        assert (await _versions(db, independent.id))[0].value == {"text": "我自己独立写下的话"}


async def test_m25_partial_and_full_invalidation_and_reconfirmation(session_factory):
    async with session_factory() as db:
        first = await _record(db, "第一条必要来源。")
        second = await _record(db, "第二条必要来源。")
        claim = await _claim(
            db, subject=f"custom.m25.{uuid4()}",
            refs=[first["ref"], second["ref"]], provenance="model_derived",
        )
        await _edges(db, claim, [first["ref"], second["ref"]])

        selected = await profile.selected_claims(
            db, OWNER, [claim.id], "self", {claim.id: 1},
        )
        assert selected[0].id == claim.id

        await dependency.invalidate_edge(
            db, OWNER, "record", first["id"], "1", "source_corrected",
        )
        with pytest.raises(LookupError, match="来源依据已失效"):
            await profile.selected_claims(
                db, OWNER, [claim.id], "self", {claim.id: 1},
            )
        await dependency.invalidate_edge(
            db, OWNER, "record", second["id"], "1", "source_erased",
        )
        with pytest.raises(LookupError, match="来源依据已失效"):
            await profile.selected_claims(
                db, OWNER, [claim.id], "self", {claim.id: 1},
            )

        # A fresh fragment must not inherit dead edges; only a genuinely
        # re-confirmed input set can make the claim current again.
        fresh = await _claim(
            db, subject=f"custom.m25.fresh.{uuid4()}",
            refs=[first["ref"], second["ref"]], provenance="model_derived",
        )
        with pytest.raises(LookupError, match="来源依据已失效"):
            await profile.selected_claims(
                db, OWNER, [fresh.id], "self", {fresh.id: 1},
            )
        copied = await dependency.clone_edges(
            db, OWNER, "claim", claim.id, 1, 2,
        )
        assert copied == 0
