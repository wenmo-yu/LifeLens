"""Round-23 R09: exact, complete source resolution across consumers."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_finding import FindingCitation, PersonalFinding
from app.models.personal_interview import PersonalInterview
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.schemas.personal_evidence import EvidenceRef, EvidenceUse
from app.services import (
    evidence_registry,
    personal_dependency,
    personal_evidence_policy,
    personal_profile,
)
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio
OWNER = "round23-source-resolution"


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
    return {
        "kind": "record", "source_id": rid, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)), "subject": "self",
    }


async def _claim(db, source_refs: list[str]) -> PersonalClaim:
    claim = PersonalClaim(
        id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
        subject_key=f"custom.round23.{uuid4()}", kind="self_report",
        privacy_scope="personal", allowed_purposes=["self", "planning"],
        revision=1, created_at=datetime.now(UTC),
    )
    db.add(claim)
    db.add(PersonalClaimVersion(
        claim_id=claim.id, revision=1, user_id=OWNER,
        subject_key=claim.subject_key, value={"text": "合成陈述"},
        date_precision="unknown", known_from=datetime.now(UTC), known_to=None,
        recorded_at=datetime.now(UTC), approval_status="confirmed",
        source_refs=source_refs, context_excerpt="合成陈述", provenance="model_derived",
    ))
    await db.flush()
    return claim


async def _finding(db, claim: PersonalClaim, records: list[dict]) -> PersonalFinding:
    finding = PersonalFinding(
        id=str(uuid4()), user_id=OWNER, identity_key=f"round23-{uuid4()}",
        current_revision=1, status="confirmed", claim_id=claim.id,
        created_at=datetime.now(UTC), updated_at=datetime.now(UTC),
    )
    db.add(finding)
    for index, ref in enumerate(records):
        db.add(FindingCitation(
            id=str(uuid4()), user_id=OWNER, finding_id=finding.id,
            finding_revision=1, source_kind="record", source_id=ref["source_id"],
            source_version="1", span_start=ref["span_start"], span_end=ref["span_end"],
            span_hash=ref["span_hash"], subject="self", role="support",
            ref_key=f"{index}" * 64, state="active",
        ))
    await db.flush()
    return finding


async def test_finding_needs_every_citation_to_resolve(session_factory):
    async with session_factory() as db:
        first = await _record(db, "第一条本人原文。")
        second = await _record(db, "第二条本人原文。")
        claim = await _claim(db, ["finding:f:1"])
        finding = await _finding(db, claim, [first, second])
        reference = f"finding:{finding.id}:1"
        resolved = await evidence_registry.resolve(db, OWNER, reference)
        assert len(resolved["excerpts"]) == 2
        broken = await db.get(PersonalRecord, second["source_id"])
        broken.deleted_at = datetime.now(UTC)
        await db.flush()
        with pytest.raises(LookupError, match="必要来源"):
            await evidence_registry.resolve(db, OWNER, reference)


async def test_finding_version_and_interview_answer_version_are_exact(session_factory):
    async with session_factory() as db:
        record = await _record(db, "版本精确性反例。")
        claim = await _claim(db, ["finding:f:1"])
        finding = await _finding(db, claim, [record])
        with pytest.raises(LookupError, match="原文依据"):
            await evidence_registry.resolve(db, OWNER, f"finding:{finding.id}:9")
        interview = PersonalInterview(
            id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
            topic="t", status="active", questions=[{"id": "q1"}],
            answers={"q1": {"answer": "回答一", "revision": 1, "skipped": False}},
            revision=1, created_at=datetime.now(UTC), updated_at=datetime.now(UTC),
        )
        db.add(interview)
        await db.flush()
        answer = dict(interview.answers["q1"])
        answer["answer"] = "回答二"
        answer["revision"] = 2
        interview.answers = {"q1": answer}
        await db.flush()
        with pytest.raises(LookupError, match="版本已变化"):
            await evidence_registry.resolve(db, OWNER, f"interview:{interview.id}:q1:1")
        current = await evidence_registry.resolve(db, OWNER, f"interview:{interview.id}:q1:2")
        assert current["excerpt"] == "回答二"


async def test_claim_source_validation_requires_exact_finding_version(session_factory):
    async with session_factory() as db:
        record = await _record(db, "确认依据。")
        claim = await _claim(db, ["finding:f:1"])
        finding = await _finding(db, claim, [record])
        await personal_profile._validate_sources(db, OWNER, [f"finding:{finding.id}:1"])
        with pytest.raises(personal_profile.ClaimError):
            await personal_profile._validate_sources(db, OWNER, [f"finding:{finding.id}"])
        with pytest.raises(personal_profile.ClaimError):
            await personal_profile._validate_sources(db, OWNER, [f"finding:{finding.id}:2"])


async def test_model_context_requires_recipient_and_full_dependencies(session_factory):
    async with session_factory() as db:
        record = await _record(db, "模型上下文原文。")
        use = EvidenceUse(action="model_context", purpose="self")
        ref = EvidenceRef(
            kind="record", source_id=record["source_id"], source_version="1",
            span_start=0, span_end=record["span_end"],
        )
        denied = await personal_evidence_policy.resolve_ref(db, OWNER, ref, use)
        assert denied["reason_code"] == "recipient_unspecified"
        allowed = await personal_evidence_policy.resolve_ref(
            db, OWNER, ref,
            EvidenceUse(action="model_context", purpose="self", recipient_fingerprint="m1"),
        )
        assert allowed["allowed"]


async def test_source_correction_clones_only_live_edges(session_factory):
    async with session_factory() as db:
        record = await _record(db, "修正传播的边。")
        claim = await _claim(db, [f"record:{record['source_id']}:1"])
        await personal_dependency.register(
            db, OWNER, "record", record["source_id"], "1",
            "claim", claim.id, 1, "source_support",
        )
        other = str(uuid4())
        await personal_dependency.register(
            db, OWNER, "record", other, "1",
            "claim", claim.id, 1, "source_support",
        )
        await personal_dependency.invalidate_edge(
            db, OWNER, "record", other, "1", "source_changed",
        )
        count = await personal_profile.flag_source_claims(
            db, OWNER, f"record:{record['source_id']}"
        )
        assert count == 1
        proposed = await db.scalar(
            select(PersonalClaimVersion).where(
                PersonalClaimVersion.claim_id == claim.id,
                PersonalClaimVersion.revision == 2,
            )
        )
        assert proposed is not None and proposed.approval_status == "proposed"
        edges = (await db.scalars(
            select(personal_dependency.PersonalDependency).where(
                personal_dependency.PersonalDependency.child_kind == "claim",
                personal_dependency.PersonalDependency.child_id == claim.id,
                personal_dependency.PersonalDependency.child_version == "2",
            )
        )).all()
        assert [(edge.parent_id, edge.state) for edge in edges] == [
            (record["source_id"], "active")
        ]
