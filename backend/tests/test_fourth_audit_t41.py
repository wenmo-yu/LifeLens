"""第四轮 T40/T41：实体版本、用途字段存在性、来源纠正与恢复保护。"""

import sqlite3
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.personal_planning import PersonalDecisionModelTask
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.runtime.backup import BackupError, backup, preview_restore, restore_snapshot
from app.schemas.personal_profile import ClaimDraft
from app.services import personal_profile as profile
from app.services import personal_record as records
from app.services import personal_reflection as reflection


def _claim(text: str, source: str = "manual:profile", **fields):
    payload = {
        "subject_key": "preferences.learning_method",
        "kind": "preference",
        "value": {"text": text},
        "source_refs": [source],
        "privacy_scope": "personal",
    }
    payload.update(fields)
    return ClaimDraft(**payload)


@pytest.mark.asyncio
async def test_b401_entity_cas_rejects_stale_fragment(session_factory):
    async with session_factory.begin() as session:
        created = await profile.create_claim(
            session, "owner", _claim("前后端都学"), approved=True,
        )
        updated = await profile.update_claim_use(
            session, "owner", created.id, created.entity_revision,
            privacy_scope="personal", allowed_purposes=["self"],
        )
        assert updated.entity_revision > created.entity_revision
        # Response must carry the real fragment revision, not a fabricated entity number.
        assert updated.revision == updated.version_revision
        with pytest.raises(profile.ClaimError, match="版本"):
            await profile.forget_claim(session, "owner", created.id, updated.revision)
        await profile.forget_claim(session, "owner", created.id, updated.entity_revision)


@pytest.mark.asyncio
async def test_b402_source_review_advances_both_version_sequences(session_factory):
    async with session_factory.begin() as session:
        created = await profile.create_claim(
            session, "owner", _claim("长期偏好", source="manual:profile"), approved=True,
        )
        row = await session.get(PersonalClaim, created.id, populate_existing=True)
        row.revision = 3
        now = datetime.now(UTC)
        session.add(PersonalClaimVersion(
            claim_id=created.id, revision=9, user_id="owner",
            subject_key=row.subject_key, value={"text": "草稿片段"},
            valid_from=None, valid_to=None, date_precision="unknown",
            known_from=now, known_to=None, recorded_at=now,
            approval_status="proposed", source_refs=["manual:profile"], supersedes_id=None,
            context_excerpt="草稿片段",
        ))
        await session.flush()

        affected = await profile.flag_source_claims(session, "owner", "manual:profile")
        assert affected >= 1
        await session.flush()
        revisions = (await session.scalars(
            select(PersonalClaimVersion.revision)
            .where(PersonalClaimVersion.claim_id == created.id)
            .order_by(PersonalClaimVersion.revision)
        )).all()
        assert revisions[-1] > 9, "new fragment revision must not reuse or go backwards"
        assert row.revision >= revisions[-1]


@pytest.mark.asyncio
async def test_b406_partial_patch_preserves_omitted_use_fields(session_factory):
    async with session_factory.begin() as session:
        created = await profile.create_claim(
            session, "owner", _claim("私密内容", privacy_scope="sensitive",
                                     allowed_purposes=["self"]),
            approved=True,
        )
        updated = await profile.update_claim_use(
            session, "owner", created.id, created.entity_revision,
            privacy_scope="sensitive", allowed_purposes=["self"],
            privacy_scope_set=False, allowed_purposes_set=True,
        )
        assert updated.privacy_scope == "sensitive"
        assert updated.allowed_purposes == ["self"]
        unchanged = await profile.update_claim_use(
            session, "owner", created.id, updated.entity_revision,
            privacy_scope=None, allowed_purposes=None,
            privacy_scope_set=False, allowed_purposes_set=False,
        )
        assert unchanged.entity_revision == updated.entity_revision, "no-op must not bump version"
        emptied = await profile.update_claim_use(
            session, "owner", created.id, unchanged.entity_revision,
            allowed_purposes=[], allowed_purposes_set=True, privacy_scope_set=False,
        )
        assert emptied.allowed_purposes == []


@pytest.mark.asyncio
async def test_b403_record_correction_marks_versioned_source_stale(session_factory):
    async with session_factory.begin() as session:
        record = await records.create_record(
            session, "owner", str(uuid4()),
            records.RecordInput(body="原来每周能投入八小时", event_date=date(2026, 1, 1)),
        )
        claim = await profile.create_claim(
            session, "owner", _claim("每周八小时", source=f"record:{record.id}:1"),
            approved=True,
        )
        now = datetime.now(UTC)
        session.add(PersonalDecisionModelTask(
            user_id="owner", id=str(uuid4()), actor_token_id="synthetic",
            decision_id=str(record.id), decision_revision=1, fingerprint="fingerprint",
            operation="interview_extract", status="applied",
            authorization={"applied_targets": [{
                "kind": "event", "id": str(record.id), "source_item": str(record.id),
                "source_status": "applied",
            }]},
            expires_at=now + timedelta(days=1), created_at=now,
        ))
        await session.flush()

        await records.edit_record(session, "owner", str(record.id), records.RecordUpdate(
            revision=record.revision, body="更正：每周只能投入四小时",
            event_date=record.event_date, correction=True,
        ))
        await session.flush()

        versions = (await session.scalars(select(PersonalClaimVersion).where(
            PersonalClaimVersion.claim_id == claim.id,
            PersonalClaimVersion.known_to.is_(None),
        ))).all()
        assert versions and all(item.approval_status == "proposed" for item in versions)
        task = (await session.scalars(select(PersonalDecisionModelTask))).one()
        assert task.authorization["applied_targets"][0]["source_status"] == "stale"


def test_b405_preview_fingerprint_binds_target_before_restore(tmp_path):
    database = tmp_path / "workspace.db"
    connection = sqlite3.connect(database)
    connection.execute("create table alembic_version (version_num text)")
    connection.execute("insert into alembic_version values ('a38f7b9d2604')")
    connection.execute("create table personal_records (id text, deleted_at text, body text)")
    connection.execute("insert into personal_records values ('r1', null, 'original')")
    connection.commit()
    connection.close()
    snapshot = backup(f"sqlite:///{database.as_posix()}", tmp_path / "backups")
    report = preview_restore(snapshot, database)
    assert report["ok"] is True
    fingerprint = report["target_fingerprint"]

    connection = sqlite3.connect(database)
    connection.execute("update personal_records set body = 'changed after preview'")
    connection.commit()
    connection.close()

    with pytest.raises(BackupError, match="预览"):
        restore_snapshot(database, snapshot, expected_target_fingerprint=fingerprint)
    connection = sqlite3.connect(database)
    assert connection.execute("select body from personal_records").fetchone() == (
        "changed after preview",
    )
    connection.close()


@pytest.mark.asyncio
async def test_b407_review_disclosure_blocks_claim_without_export(session_factory):
    async with session_factory.begin() as session:
        claim = await profile.create_claim(
            session, "owner", _claim("只适合自己看"), approved=True,
        )
        await profile.update_claim_use(
            session, "owner", claim.id, claim.entity_revision,
            privacy_scope="personal", allowed_purposes=["self"],
        )
        review = await reflection.create_review(session, "owner", reflection.ReviewInput(
            request_key=str(uuid4()), period_type="week", period_start=date(2026, 1, 5),
        ))
        row = await session.get(reflection.PersonalReview, review.id, populate_existing=True)
        row.input_snapshot = {
            **row.input_snapshot,
            "claims": [{"id": claim.id, "excerpt": "只适合自己看"}],
        }
        await session.flush()
        stored = await reflection.read_review(session, "owner", review.id)
        with pytest.raises(reflection.ReflectionConflict, match="披露"):
            await reflection.require_review_disclosure(session, "owner", stored)
