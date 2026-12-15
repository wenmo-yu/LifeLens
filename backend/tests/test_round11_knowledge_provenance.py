"""Round-11 regressions: F3 legacy knowledge provenance classification.

Every Claim/Finding version (current and historical) must receive an explicit
server-side provenance during the maintenance upgrade: provable manual,
source-attested or derived rows keep working; rows without proof are
quarantined as ``legacy_unknown`` and never promoted to independent; no
dependency edge is fabricated or revived. Re-running is idempotent.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models.personal_dependency import PersonalDependency
from app.models.personal_finding import (
    FindingCitation,
    PersonalFinding,
    PersonalFindingVersion,
)
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.services import personal_dependency as dependency
from app.services import personal_profile as profile
from app.services.intelligence import migration

pytestmark = pytest.mark.asyncio
OWNER = "round11-provenance-owner"
NOW = datetime.now(UTC)


async def _claim(
    db, *, refs: list, provenance: str | None = None,
    finding_id: str | None = None, revision: int = 1,
) -> tuple[str, int]:
    claim_id = str(uuid4())
    db.add(PersonalClaim(
        id=claim_id, user_id=OWNER, request_key=str(uuid4()),
        subject_key=f"custom.r11.{claim_id[:8]}", kind="preference",
        privacy_scope="personal", allowed_purposes=["self", "planning"],
        revision=1, created_at=NOW,
    ))
    await db.flush()
    db.add(PersonalClaimVersion(
        claim_id=claim_id, revision=revision, user_id=OWNER,
        subject_key=f"custom.r11.{claim_id[:8]}", value={"text": "测试陈述"},
        valid_from=None, valid_to=None, date_precision="day",
        known_from=NOW, known_to=None, recorded_at=NOW,
        approval_status="confirmed", source_refs=refs, supersedes_id=None,
        context_excerpt="测试陈述", provenance=provenance,
    ))
    if finding_id:
        db.add(PersonalFinding(
            id=finding_id, user_id=OWNER, identity_key=str(uuid4()),
            kind="atomic", current_revision=1, status="confirmed",
            claim_id=claim_id, created_at=NOW, updated_at=NOW,
        ))
    await db.flush()
    return claim_id, revision


def _edge(
    claim_id: str, revision: int, *, kind: str = "record",
    source_id: str = "rec-1", source_version: str = "1",
    state: str = "active",
) -> PersonalDependency:
    return PersonalDependency(
        id=str(uuid4()), owner_id=OWNER, parent_kind=kind, parent_id=source_id,
        parent_version=source_version, child_kind="claim", child_id=claim_id,
        child_version=str(revision), edge_kind="source_support",
        provenance="derived", role="support", state=state, created_at=NOW,
        invalidated_at=NOW if state == "invalidated" else None, reason=None,
    )


async def _read_claim(db, claim_id: str, revision: int) -> PersonalClaimVersion:
    db.expire_all()
    row = await db.get(
        PersonalClaimVersion, (claim_id, revision), populate_existing=True,
    )
    assert row is not None
    return row


async def test_classifies_all_versions_from_real_evidence_and_is_idempotent(
    session_factory,
):
    async with session_factory.begin() as db:
        manual_id, manual_rev = await _claim(db, refs=["manual:profile"])
        empty_id, empty_rev = await _claim(db, refs=[])
        attested_id, attested_rev = await _claim(db, refs=["record:rec-1:1"])
        db.add(_edge(attested_id, attested_rev))
        missing_id, missing_rev = await _claim(db, refs=["record:rec-2:1"])
        mixed_id, mixed_rev = await _claim(
            db, refs=["manual:profile", "record:rec-1:1"],
        )
        db.add(_edge(mixed_id, mixed_rev))
        derived_id, derived_rev = await _claim(db, refs=["finding:find-1:1"])
        lineage_finding = str(uuid4())
        lineage_id, lineage_rev = await _claim(db, refs=[], finding_id=lineage_finding)
        existing_id, existing_rev = await _claim(
            db, refs=["record:rec-9:1"], provenance="adopted_derived",
        )

        # Finding: current version has exact citations, historical version does not.
        cited_id = str(uuid4())
        db.add(PersonalFinding(
            id=cited_id, user_id=OWNER, identity_key=str(uuid4()), kind="atomic",
            current_revision=2, status="confirmed", claim_id=None,
            created_at=NOW, updated_at=NOW,
        ))
        await db.flush()
        for revision in (1, 2):
            db.add(PersonalFindingVersion(
                finding_id=cited_id, revision=revision, user_id=OWNER,
                statement=f"候选 {revision}", category="preference",
                modality="assertion", known_from=NOW,
                statement_hash=str(uuid4()), status_snapshot="confirmed",
            ))
        db.add(FindingCitation(
            id=str(uuid4()), user_id=OWNER, finding_id=cited_id,
            finding_revision=1, source_kind="record", source_id="rec-1",
            source_version="1", origin_hint=None, span_start=0, span_end=4,
            span_hash="h", subject="self", role="support",
            identity_revision=None, observed_at=None, ref_key="record:rec-1:1",
            state="active",
        ))
        await db.flush()

        stats = await migration.migrate_knowledge_provenance(db, OWNER)
        assert stats["claims"] == 8
        assert stats["claim_versions"] == 8
        assert stats["claim_manual_independent"] == 2
        assert stats["claim_source_attested"] == 2
        assert stats["claim_model_derived"] == 2
        assert stats["claim_legacy_unknown"] == 1
        assert stats["finding_versions"] == 2
        assert stats["finding_model_derived"] == 1
        assert stats["finding_legacy_unknown"] == 1
        assert stats["claims_classified"] == 7  # explicit adopted_derived kept
        assert stats["findings_classified"] == 2

        assert (await _read_claim(db, manual_id, manual_rev)).provenance == (
            "manual_independent"
        )
        assert (await _read_claim(db, empty_id, empty_rev)).provenance == (
            "manual_independent"
        )
        assert (await _read_claim(db, attested_id, attested_rev)).provenance == (
            "source_attested"
        )
        assert (await _read_claim(db, missing_id, missing_rev)).provenance == (
            "legacy_unknown"
        )
        assert (await _read_claim(db, mixed_id, mixed_rev)).provenance == (
            "source_attested"
        )
        assert (await _read_claim(db, derived_id, derived_rev)).provenance == (
            "model_derived"
        )
        assert (await _read_claim(db, lineage_id, lineage_rev)).provenance == (
            "model_derived"
        )
        assert (await _read_claim(db, existing_id, existing_rev)).provenance == (
            "adopted_derived"
        )
        assert (await db.get(PersonalFindingVersion, (cited_id, 1))).provenance == (
            "model_derived"
        )
        assert (await db.get(PersonalFindingVersion, (cited_id, 2))).provenance == (
            "legacy_unknown"
        )

        summary = await migration.knowledge_provenance_summary(db, OWNER)
        assert summary["unclassified"] == 0
        assert summary["claim_manual_independent"] == 2
        assert summary["claim_source_attested"] == 2
        # Two classified model_derived + the kept explicit adopted_derived.
        assert summary["claim_derived"] == 3
        assert summary["claim_quarantined"] == 1
        assert summary["finding_derived"] == 1
        assert summary["finding_quarantined"] == 1

        # Migration never fabricated edges.
        edge_count = await db.scalar(
            select(func.count()).where(PersonalDependency.owner_id == OWNER)
        )
        assert edge_count == 2

        again = await migration.migrate_knowledge_provenance(db, OWNER)
        assert again["claims_classified"] == 0
        assert again["findings_classified"] == 0
        assert again["already_classified"] == 10
        assert (
            await _read_claim(db, missing_id, missing_rev)
        ).provenance == "legacy_unknown"


async def test_quarantined_claim_is_not_current_authority_and_has_no_fake_confirm(
    session_factory,
):
    async with session_factory.begin() as db:
        claim_id, revision = await _claim(db, refs=["record:missing:1"])
        # Unclassified legacy claim blocks cutover readiness...
        state = await migration.owner_migration_status(db, OWNER)
        assert state["status"] == migration.OWNER_PENDING
        assert state["report"]["knowledge_provenance"]["claim_unclassified"] == 1
        with pytest.raises(migration.OwnerMigrationRequired):
            await migration.require_owner_ready(db, OWNER)

        # ...and the upgrade classifies it as quarantined, not independent.
        result = await migration.run_upgrade(db, OWNER, batch=50)
        assert result["owner_state"]["ready"] is True
        assert result["knowledge_provenance"]["claim_legacy_unknown"] == 1
        row = await _read_claim(db, claim_id, revision)
        assert row.provenance == "legacy_unknown"

        decision = await dependency.eligibility(
            db, OWNER, "claim", claim_id, revision,
            persisted_provenance=row.provenance, source_refs=row.source_refs,
        )
        assert decision == "legacy_quarantined"
        with pytest.raises(LookupError):
            await profile.selected_claims(db, OWNER, [claim_id], "planning")
        with pytest.raises(profile.ClaimError, match="无法自动核对"):
            await profile.decide_claim(db, OWNER, claim_id, revision, "confirm")

        # Explicit new independent statement remains the legal path.
        created = await profile.create_claim(
            db, OWNER, {
                "subject_key": row.subject_key, "kind": "preference",
                "value": {"text": "我确认重新建立这条陈述。"},
                "privacy_scope": "personal", "allowed_purposes": ["self"],
                "date_precision": "day",
            }, approved=True,
        )
        assert created.provenance == "manual_independent"
        assert profile._claim_provenance(["chat-insight:x:1"]) == "model_derived"


async def test_attested_claim_keeps_invalidated_edge_and_derived_needs_edges(
    session_factory,
):
    async with session_factory.begin() as db:
        stale_id, stale_rev = await _claim(db, refs=["record:rec-stale:1"])
        db.add(_edge(
            stale_id, stale_rev, source_id="rec-stale", state="invalidated",
        ))
        derived_id, derived_rev = await _claim(db, refs=["finding:f-1:1"])
        await db.flush()

        stats = await migration.migrate_knowledge_provenance(db, OWNER)
        assert stats["claim_source_attested"] == 1
        assert stats["claim_model_derived"] == 1

        stale = await _read_claim(db, stale_id, stale_rev)
        assert stale.provenance == "source_attested"
        assert await dependency.eligibility(
            db, OWNER, "claim", stale_id, stale_rev,
            persisted_provenance=stale.provenance, source_refs=stale.source_refs,
        ) == "dependencies_invalid"
        edge = await db.scalar(
            select(PersonalDependency).where(
                PersonalDependency.child_id == stale_id,
            )
        )
        assert edge is not None and edge.state == "invalidated"

        derived = await _read_claim(db, derived_id, derived_rev)
        assert derived.provenance == "model_derived"
        assert await dependency.eligibility(
            db, OWNER, "claim", derived_id, derived_rev,
            persisted_provenance=derived.provenance,
            source_refs=derived.source_refs,
        ) == "dependencies_invalid"
        assert await db.scalar(
            select(func.count()).where(PersonalDependency.child_id == derived_id)
        ) == 0


async def test_migrated_finding_history_declares_provenance_explicitly(
    session_factory,
):
    from app.models.chat_archive import (
        ChatArchiveMessage,
        ChatArchiveSession,
        ChatInsight,
        ChatInsightCitation,
    )

    async with session_factory.begin() as db:
        session_id = str(uuid4())
        db.add(ChatArchiveSession(
            id=session_id, user_id=OWNER, account="acc", source_key="r11-s",
            title="t", kind="direct", platform="wechat", participants={},
            self_sender="me", revision=1,
        ))
        await db.flush()
        text = "我偏好晚上学习"
        message_id = str(uuid4())
        db.add(ChatArchiveMessage(
            id=message_id, session_id=session_id, source_key="r11-m",
            sender="me", occurred_at=NOW, text=text, kind="text",
            stable_id=True, content_hash="r11-h", subject="self",
        ))
        insight_id = str(uuid4())
        db.add(ChatInsight(
            id=insight_id, user_id=OWNER, run_id=str(uuid4()),
            identity="r11-insight", kind="preference", topic_key="learning",
            stance="positive", statement=text, limitation="", status="confirmed",
            level="self_report", revision=1, created_at=NOW,
            history=[{
                "statement": "旧版本陈述", "status": "needs_review",
                "known_at": NOW.isoformat(),
            }],
        ))
        await db.flush()
        db.add(ChatInsightCitation(
            insight_id=insight_id, message_id=message_id, start=0,
            end=len(text), role="support", subject="self",
        ))
        await db.flush()

        stats = await migration.migrate_all(db, OWNER, batch=50)
        assert stats["created"] == 1
        finding = await db.scalar(
            select(PersonalFinding).where(PersonalFinding.user_id == OWNER)
        )
        assert finding is not None
        versions = list(await db.scalars(
            select(PersonalFindingVersion)
            .where(PersonalFindingVersion.finding_id == finding.id)
            .order_by(PersonalFindingVersion.revision)
        ))
        assert [row.provenance for row in versions] == [
            "model_derived", "legacy_unknown",
        ]
        report = await migration.reconcile(db, OWNER)
        assert report["knowledge_provenance"]["finding_unclassified"] == 0
        assert report["knowledge_provenance"]["finding_quarantined"] == 1
