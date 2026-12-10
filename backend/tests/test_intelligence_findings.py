"""M1.2 Finding kernel: exact evidence, L0 manual path and confirmation transaction."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_profile import (
    PersonalClaim,
    PersonalClaimVersion,
    PersonalImportBatch,
    PersonalImportMessage,
)
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services import personal_dependency as dependency
from app.services.intelligence import adoption, findings
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio

OWNER = "m1-finding-owner"
OTHER = "m1-other-owner"


def _now() -> datetime:
    return datetime.now(UTC)


async def _seed_record(db, owner: str, text: str, note: str = "self_note") -> tuple[str, dict]:
    record_id = str(uuid4())
    db.add(PersonalRecord(
        id=record_id, user_id=owner, request_key=str(uuid4()),
        recorded_at=_now(), revision=1,
    ))
    db.add(PersonalRecordVersion(
        record_id=record_id, revision=1, body=text, event_date=date(2026, 9, 8),
        source_note=note,
    ))
    await db.flush()
    ref = {
        "kind": "record", "source_id": record_id, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support",
    }
    return record_id, ref


async def _seed_import(db, owner: str, text: str) -> tuple[str, dict]:
    batch_id = str(uuid4())
    db.add(PersonalImportBatch(
        id=batch_id, user_id=owner, request_key=str(uuid4()),
        source_hash=str(uuid4()), filename="chat.jsonl", source_format="claude",
        summary={}, created_at=_now(), deleted_at=None,
    ))
    message_id = str(uuid4())
    db.add(PersonalImportMessage(
        id=message_id, user_id=owner, batch_id=batch_id, identity="m1",
        content_version="v1", message_id="m1", role="user", branch="main",
        occurred_at=_now(), content=text, primary_branch=True,
    ))
    await db.flush()
    ref = {
        "kind": "import_item", "source_id": message_id, "source_version": "v1",
        "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support",
    }
    return message_id, ref


async def test_l0_finding_creation_and_confirmation(session_factory):
    """M21/M22: four source types produce findings; confirmation creates one claim."""
    async with session_factory() as db:
        text = "我比较喜欢上午集中学习。"
        _record_id, ref = await _seed_record(db, OWNER, text)
        created = await findings.create(
            db, OWNER, refs=[ref], statement="用户偏好上午学习",
            category="preference", modality="assertion",
        )
        assert created["effect"] == "created"
        assert created["status"] == "needs_review"
        finding_id = created["finding_id"]
        detail = await findings.detail(db, OWNER, finding_id)
        assert detail["citations"][0]["source_kind"] == "record"
        assert detail["citations"][0]["span_end"] == len(text)

        # Confirm via the exact transaction.
        result = await adoption.confirm_finding(
            db, OWNER, request_key="confirm-1", finding_id=finding_id,
            expected_finding_revision=created["revision"],
            expected_statement_hash=created["statement_hash"],
            decision="confirm", approved_statement="我更适合上午集中学习。",
            applicability="current", date_precision="day",
            purposes=["self"], privacy_scope="personal",
        )
        assert result["status"] == "confirmed"
        assert result["claim_id"]
        claim = await db.get(PersonalClaim, result["claim_id"])
        assert claim.user_id == OWNER
        versions = await db.scalars(
            select(PersonalClaimVersion).where(
                PersonalClaimVersion.claim_id == claim.id
            )
        )
        assert len(versions.all()) == 1
        assert claim.allowed_purposes == ["self"]

        # Dependency registered: deleting the source must invalidate the claim.
        assert await dependency.active(
            db, OWNER, "claim", claim.id, child_version=result["claim_version"]
        )


async def test_confirmation_idempotency_and_conflict(session_factory):
    """M22: same key+digest replays; same key+different content conflicts."""
    async with session_factory() as db:
        text = "我计划每周写三次学习笔记。"
        _message_id, ref = await _seed_import(db, OWNER, text)
        created = await findings.create(
            db, OWNER, refs=[ref], statement="每周写三次笔记的计划",
            category="intention", modality="intention",
        )
        payload = dict(
            finding_id=created["finding_id"],
            expected_finding_revision=created["revision"],
            decision="confirm", purposes=["self"],
        )
        first = await adoption.confirm_finding(db, OWNER, request_key="idem-1", **payload)
        replay = await adoption.confirm_finding(db, OWNER, request_key="idem-1", **payload)
        assert replay["replayed"] is True
        assert replay["claim_id"] == first["claim_id"]

        with pytest.raises(adoption.AdoptionError):
            await adoption.confirm_finding(
                db, OWNER, request_key="idem-1",
                finding_id=created["finding_id"],
                expected_finding_revision=created["revision"],
                decision="confirm", approved_statement="完全不同的新结论",
            )


async def test_finding_identity_exact_and_rejection(session_factory):
    """M19: same evidence+span reuses one finding; different source stays separate."""
    async with session_factory() as db:
        text = "这周我实际阅读了两章。"
        record_id, ref = await _seed_record(db, OWNER, text)
        first = await findings.create(
            db, OWNER, refs=[ref], statement="实际阅读两章", category="experience"
        )
        replay = await findings.create(
            db, OWNER, refs=[ref], statement="实际阅读两章", category="experience"
        )
        assert replay["finding_id"] == first["finding_id"]
        assert replay["effect"] == "reused"

        # A different source with identical text must not be merged.
        other_id, other_ref = await _seed_record(db, OWNER, text)
        second = await findings.create(
            db, OWNER, refs=[other_ref], statement="实际阅读两章", category="experience"
        )
        assert second["finding_id"] != first["finding_id"]

        # Reject: no claim is created.
        result = await adoption.confirm_finding(
            db, OWNER, request_key="reject-1",
            finding_id=first["finding_id"], expected_finding_revision=first["revision"],
            decision="reject",
        )
        assert result["status"] == "rejected"
        assert result["claim_id"] is None
        assert other_id and record_id


async def test_bad_span_and_cross_owner_denied(session_factory):
    """M09/M10: forged span_hash and cross-owner refs are denied with no body."""
    async with session_factory() as db:
        text = "只属于甲的私人记录。"
        _record_id, ref = await _seed_record(db, OWNER, text)
        forged = {**ref, "span_hash": "0" * 64}
        with pytest.raises(refs.RefError):
            await findings.create(db, OWNER, refs=[forged], statement="伪造引用")
        with pytest.raises(refs.RefError):
            await findings.create(db, OTHER, refs=[ref], statement="越权引用")


async def test_unicode_codepoint_spans(session_factory):
    """M10: spans are Unicode code points; emoji/combining/CRLF hash exactly."""
    texts = [
        "我喜欢😀表情学习。",
        "e\u0301 组合字符也重要。",
        "第一行\r\n第二行内容。",
    ]
    async with session_factory() as db:
        for index, text in enumerate(texts):
            start = text.index("学习") if "学习" in text else 1
            end = start + 2 if "学习" in text else 2
            _record_id, ref = await _seed_record(db, f"{OWNER}-{index}", text)
            # Use an explicit code point span.
            ref = {**ref, "span_start": start, "span_end": end,
                   "span_hash": refs.span_hash(text, start, end)}
            created = await findings.create(
                db, f"{OWNER}-{index}", refs=[ref], statement=text[start:end]
            )
            detail = await findings.detail(db, f"{OWNER}-{index}", created["finding_id"])
            assert detail["citations"][0]["span_hash"] == ref["span_hash"]
            span = detail["citations"][0]
            assert span["span_end"] - span["span_start"] == end - start


async def test_multifragment_claim_preserved(session_factory):
    """M26: re-confirming one fragment must not close a non-overlapping period."""
    from datetime import date

    async with session_factory() as db:
        text = "我在不同时期有不同学习偏好。"
        _record_id, ref = await _seed_record(db, OWNER, text)
        created = await findings.create(
            db, OWNER, refs=[ref], statement="早期偏好上午学习",
            category="preference",
        )
        first = await adoption.confirm_finding(
            db, OWNER, request_key="frag-1",
            finding_id=created["finding_id"],
            expected_finding_revision=created["revision"],
            decision="confirm", approved_statement="早期偏好上午学习",
            applicability="bounded", valid_from=date(2025, 1, 1), valid_to=date(2025, 6, 1),
            purposes=["self"],
        )
        claim_id = first["claim_id"]
        # Re-confirm the same finding for a distinct, non-overlapping period.
        detail = await findings.detail(db, OWNER, created["finding_id"])
        second = await adoption.confirm_finding(
            db, OWNER, request_key="frag-2",
            finding_id=created["finding_id"],
            expected_finding_revision=detail["revision"],
            decision="confirm", approved_statement="后期偏好晚上学习",
            applicability="bounded", valid_from=date(2025, 7, 1), valid_to=date(2025, 12, 1),
            purposes=["self"],
        )
        assert second["claim_id"] == claim_id, "重核必须复用同一 Claim 实体"
        versions = (await db.scalars(
            select(PersonalClaimVersion).where(PersonalClaimVersion.claim_id == claim_id)
        )).all()
        current = [item for item in versions if item.known_to is None]
        # Two non-overlapping current fragments coexist.
        assert len(current) >= 2
        periods = {(item.valid_from, item.valid_to) for item in current}
        assert (date(2025, 1, 1), date(2025, 6, 1)) in periods


async def test_partial_interval_preserves_remainder(session_factory):
    """3.5: re-confirming a partially overlapping period keeps the old remainder."""
    from datetime import date

    async with session_factory() as db:
        text = "我的学习时段会有变化。"
        _rid, ref = await _seed_record(db, OWNER, text)
        created = await findings.create(
            db, OWNER, refs=[ref], statement="长期上午学习", category="preference")
        first = await adoption.confirm_finding(
            db, OWNER, request_key="interval-1",
            finding_id=created["finding_id"],
            expected_finding_revision=created["revision"],
            decision="confirm", approved_statement="长期上午学习",
            applicability="bounded", valid_from=date(2025, 1, 1),
            valid_to=date(2025, 12, 31), purposes=["self"],
        )
        # Re-confirm only for the middle of the period (Jul-Aug).
        detail = await findings.detail(db, OWNER, created["finding_id"])
        second = await adoption.confirm_finding(
            db, OWNER, request_key="interval-2",
            finding_id=created["finding_id"],
            expected_finding_revision=detail["revision"],
            decision="confirm", approved_statement="夏季改晚上学习",
            applicability="bounded", valid_from=date(2025, 7, 1),
            valid_to=date(2025, 8, 31), purposes=["self"],
        )
        assert second["claim_id"] == first["claim_id"]
        live = (await db.scalars(
            select(PersonalClaimVersion).where(
                PersonalClaimVersion.claim_id == first["claim_id"],
                PersonalClaimVersion.known_to.is_(None),
            )
        )).all()
        periods = {(v.valid_from, v.valid_to) for v in live if v.value and "text" in v.value}
        # Half-open remainders before/after the new Jul-Aug segment are kept.
        assert (date(2025, 1, 1), date(2025, 7, 1)) in periods
        assert (date(2025, 8, 31), date(2025, 12, 31)) in periods
        assert (date(2025, 7, 1), date(2025, 8, 31)) in periods


async def test_stale_entity_revision_aborts_before_write(session_factory):
    """3.5: a stale Claim entity CAS must abort before any version is written."""
    from app.services import personal_profile as profile

    async with session_factory() as db:
        text = "CAS 前置检查。"
        _rid, ref = await _seed_record(db, OWNER, text)
        created = await findings.create(
            db, OWNER, refs=[ref], statement="CAS 测试", category="fact")
        first = await adoption.confirm_finding(
            db, OWNER, request_key="cas-1",
            finding_id=created["finding_id"],
            expected_finding_revision=created["revision"],
            decision="confirm", approved_statement="CAS 测试",
            purposes=["self"],
        )
        claim_id = first["claim_id"]
        before = len((await db.scalars(
            select(PersonalClaimVersion).where(PersonalClaimVersion.claim_id == claim_id)
        )).all())
        with pytest.raises(profile.ClaimError):
            await profile.upsert_from_finding(
                db, OWNER, finding_id=created["finding_id"],
                statement="不应写入", subject_key="custom.finding.fact", kind="fact",
                source_refs=[f"finding:{created['finding_id']}:1"],
                claim_id=claim_id, expected_entity_revision=999,
            )
        after = len((await db.scalars(
            select(PersonalClaimVersion).where(PersonalClaimVersion.claim_id == claim_id)
        )).all())
        assert after == before, "CAS 失败后不得写入任何版本"
