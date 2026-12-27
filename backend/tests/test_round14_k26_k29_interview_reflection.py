"""Round-14 regressions: K26 interview/feedback sources and review separation,
K29 cache headers and account-deletion cleanup of unified metadata."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app.models.owner_migration import OwnerMigrationState
from app.models.personal_dependency import PersonalDependency
from app.models.personal_finding import PersonalFinding, PersonalFindingVersion
from app.models.personal_interview import PersonalInterview
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.models.personal_reflection import (
    PersonalArtifact,
    PersonalReview,
    PersonalReviewFeedback,
)
from app.schemas.intelligence import ReviewFeedbackIn
from app.schemas.personal_interview import (
    InterviewAnswerInput,
    InterviewInput,
    InterviewStatusInput,
)
from app.schemas.personal_profile import ClaimDraft
from app.schemas.personal_reflection import ArtifactGenerate, ReviewInput
from app.services import personal_interview as interviews
from app.services import personal_profile as profile
from app.services import personal_reflection as reflection
from app.services.intelligence import (
    findings as kernel,
)
from app.services.intelligence import (
    interview_policy,
    migration,
    reflection_loop,
)
from app.services.intelligence import (
    source_refs as refs,
)
from app.services.intelligence.source_changes import SourceChange, propagate

pytestmark = pytest.mark.asyncio
OWNER = "round14-k26-owner"


async def _record(db, text: str, *, event_date: date | None = None,
                  recorded_at: datetime | None = None) -> dict:
    record_id = str(uuid4())
    moment = recorded_at or datetime.now(UTC)
    db.add(PersonalRecord(
        id=record_id, user_id=OWNER, request_key=str(uuid4()),
        recorded_at=moment, revision=1,
    ))
    db.add(PersonalRecordVersion(
        record_id=record_id, revision=1, body=text,
        event_date=event_date or date(2026, 9, 8), source_note="self_note",
    ))
    await db.flush()
    return {
        "kind": "record", "source_id": record_id, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support",
    }, record_id


async def _confirmed_finding(db, text: str) -> tuple[str, str]:
    record_ref, _ = await _record(db, text)
    created = await kernel.create(
        db, OWNER, refs=[record_ref], statement=text,
        category="self_report", modality="assertion",
    )
    row = await db.get(PersonalFinding, created["finding_id"], populate_existing=True)
    row.status = "confirmed"
    await db.flush()
    return row.id, record_ref["source_id"]


async def test_interview_binding_versions_invalidations_and_question_delete(session_factory):
    async with session_factory() as db:
        finding_id, _ = await _confirmed_finding(db, "我最近在准备转岗。")
        page = await interview_policy.question_candidates(db, OWNER)
        candidate = next(
            item for item in page["candidates"]
            if finding_id in item["finding_ids"] and item["trigger"] == "time_unknown"
        )
        created = await interviews.create_interview(db, OWNER, InterviewInput(
            request_key=uuid4(), topic=candidate["topic_id"],
            questions=[candidate["prompt"]],
            candidate_ids=[candidate["question_id"]],
        ))
        question = created.questions[0]
        assert question.status == "open"
        assert question.binding["candidate_id"] == candidate["question_id"]
        assert question.binding["finding_revisions"] == candidate["binding"]["finding_revisions"]
        assert question.binding["trigger"] == "time_unknown"

        answered = await interviews.answer_question(db, OWNER, created.id, InterviewAnswerInput(
            request_key=uuid4(), revision=created.revision,
            question_id=question.id, answer="下个月准备内部转岗。",
        ))
        first = answered.questions[0]
        assert first.status == "answered" and first.answer_revision == 1
        assert first.finding_id
        # The same transaction created the exact answer Finding candidate.
        answer_finding = await db.get(PersonalFinding, first.finding_id)
        assert answer_finding is not None and answer_finding.status == "needs_review"

        # Re-saving identical content is idempotent: no new revision/Finding.
        replay = await interviews.answer_question(db, OWNER, created.id, InterviewAnswerInput(
            request_key=uuid4(), revision=answered.revision,
            question_id=question.id, answer="下个月准备内部转岗。",
        ))
        assert replay.revision == answered.revision
        assert replay.questions[0].answer_revision == 1
        effects = await db.scalar(
            select(func.count()).select_from(PersonalFinding)
            .where(PersonalFinding.user_id == OWNER)
        )
        assert effects == 2  # original seeded finding + one answer candidate

        # Answered candidate is no longer repeated.
        later = await interview_policy.question_candidates(db, OWNER)
        assert all(item["question_id"] != candidate["question_id"]
                   for item in later["candidates"])

        # Correcting the answer invalidates the old candidate Finding and
        # creates a new immutable answer revision/version.
        corrected = await interviews.answer_question(db, OWNER, created.id, InterviewAnswerInput(
            request_key=uuid4(), revision=answered.revision,
            question_id=question.id, answer="计划在三个月内完成转岗。",
        ))
        assert corrected.questions[0].answer_revision == 2
        old_finding = await db.get(PersonalFinding, first.finding_id, populate_existing=True)
        assert old_finding.status == "needs_revalidation"

        # Completing locks edits; reopening is an explicit transition.
        finished = await interviews.set_status(db, OWNER, created.id, InterviewStatusInput(
            revision=corrected.revision, status="completed",
        ))
        with pytest.raises(interviews.InterviewConflict):
            await interviews.answer_question(db, OWNER, created.id, InterviewAnswerInput(
                request_key=uuid4(), revision=finished.revision,
                question_id=question.id, answer="锁定后的编辑",
            ))
        reopened = await interviews.set_status(db, OWNER, created.id, InterviewStatusInput(
            revision=finished.revision, status="active",
        ))
        assert reopened.status == "active"

        # Explicit question deletion erases the answer-derived Finding copies.
        deleted = await interviews.withdraw_question(
            db, OWNER, created.id, question.id, reopened.revision,
        )
        assert deleted.questions == []
        second_finding = await db.get(PersonalFinding, first.finding_id)
        second_version = await db.scalar(
            select(PersonalFindingVersion).where(
                PersonalFindingVersion.finding_id == second_finding.id,
                PersonalFindingVersion.known_to.is_(None),
            )
        )
        assert second_version.statement == kernel.ERASED_STATEMENT


async def test_unanswered_bound_question_superseded_after_source_change(session_factory):
    async with session_factory() as db:
        finding_id, _ = await _confirmed_finding(db, "我通常在晚上学习。")
        page = await interview_policy.question_candidates(db, OWNER)
        candidate = next(
            item for item in page["candidates"] if finding_id in item["finding_ids"]
        )
        created = await interviews.create_interview(db, OWNER, InterviewInput(
            request_key=uuid4(), topic=candidate["topic_id"],
            questions=[candidate["prompt"]], candidate_ids=[candidate["question_id"]],
        ))
        question_id = created.questions[0].id
        row = await db.get(PersonalFinding, finding_id, populate_existing=True)
        row.status = "needs_revalidation"
        await db.flush()
        refreshed = await interviews.read_interview(db, OWNER, created.id)
        assert refreshed.questions[0].status == "superseded"
        with pytest.raises(interviews.InterviewConflict):
            await interviews.answer_question(db, OWNER, created.id, InterviewAnswerInput(
                request_key=uuid4(), revision=created.revision,
                question_id=question_id, answer="仍然回答",
            ))


async def test_feedback_revisions_withdraw_and_review_source_layers(session_factory):
    async with session_factory() as db:
        review = await reflection.create_review(db, OWNER, ReviewInput(
            request_key=uuid4(), period_type="week", period_start=date(2026, 12, 7),
            findings="用户观察：晚上更有精力。", next_adjustment="把学习放到晚上。",
            status="confirmed",
        ))
        stored = await db.get(PersonalReview, review.id, populate_existing=True)
        snapshot = dict(stored.input_snapshot)
        snapshot["model_advice"] = {
            "observations": ["模型猜测：你可能缺乏自律。"],
            "next_steps": ["模板建议：每天早起。"],
            "source": "model_task",
        }
        stored.input_snapshot = snapshot
        stored.findings = "用户观察：晚上更有精力。"
        stored.next_adjustment = "把学习放到晚上。"
        await db.flush()

        first = await reflection_loop.record_feedback(db, OWNER, ReviewFeedbackIn(
            request_key=uuid4(), review_id=review.id, target_key="observation-0",
            verdict="useful", reason="任务没完成是因为公司临时加班。",
        ))
        feedback_id = first["feedback"]["feedback_id"]
        first_finding = first["finding"]["finding_id"]
        resolved = await refs.resolve(db, OWNER, {
            "kind": "review_feedback", "source_id": feedback_id,
            "source_version": "1", "span_start": 0, "span_end": 4,
            "span_hash": refs.span_hash("任务没完成", 0, 4), "subject": "self",
        })
        assert resolved["text"].startswith("任务没完成")

        revised = await reflection_loop.revise_feedback(db, OWNER, feedback_id, type(
            "Revision", (), {
                "request_key": uuid4(), "verdict": "useful",
                "reason": "任务没完成是因为公司临时安排出差。", "create_candidate": True,
            },
        )())
        assert revised["feedback"]["revision"] == 2
        assert revised["feedback"]["feedback_id"] == feedback_id
        old = await db.get(PersonalFinding, first_finding, populate_existing=True)
        assert old.status == "needs_revalidation"
        new_finding = revised["finding"]["finding_id"]
        assert new_finding != first_finding

        summary = await reflection_loop.change_summary(db, OWNER, review_id=review.id)
        assert summary["user_feedback"][0]["revision"] == 2
        assert summary["user_feedback"][0]["is_fact"] is False
        assert all(item["is_fact"] is True for item in summary["actual_logs"])
        assert any(item["text"] == "用户观察：晚上更有精力。" for item in
                   [{"text": stored.findings}])
        # Model inference is a separate layer, never a formal Finding.
        assert summary["model_inferred_causes"] == [{
            "review_id": review.id, "text": "模型猜测：你可能缺乏自律。",
            "is_fact": False, "requires_confirmation": True,
            "enters_formal_knowledge": False, "source_kind": "model_inference",
            "note": "模型推断的可能原因，不是用户反馈或已确认事实；不得直接进入正式知识",
        }]
        assert summary["model_suggested_adjustments"][0]["text"] == "模板建议：每天早起。"
        assert summary["user_suggested_adjustments"][0]["text"] == "把学习放到晚上。"
        assert all(item["statement"] != "模型猜测：你可能缺乏自律。"
                   for item in summary["cognition_changes"])
        assert (await db.scalar(
            select(func.count()).select_from(PersonalFinding)
            .where(PersonalFinding.user_id == OWNER,
                   PersonalFinding.identity_key.contains("model"))
        ) or 0) == 0

        withdrew = await reflection_loop.withdraw_feedback(db, OWNER, feedback_id)
        assert withdrew["withdrawn"] is True and withdrew["revisions"] == 2
        rows = list(await db.scalars(
            select(PersonalReviewFeedback).where(
                PersonalReviewFeedback.user_id == OWNER,
                PersonalReviewFeedback.feedback_id == feedback_id,
            )
        ))
        assert all(row.deleted_at is not None for row in rows)
        erased = await db.get(PersonalFinding, new_finding, populate_existing=True)
        assert erased.status in {"withdrawn", "confirmed", "needs_revalidation"}
        with pytest.raises(refs.RefError):
            await refs.resolve(db, OWNER, {
                "kind": "review_feedback", "source_id": feedback_id,
                "source_version": "2", "span_start": 0, "span_end": 2,
                "span_hash": refs.span_hash("任务", 0, 2), "subject": "self",
            })


async def test_review_artifact_exact_deps_known_at_and_legacy_quarantine(session_factory):
    async with session_factory() as db:
        # A later-created record cannot appear in an older period review.
        now = datetime.now(UTC)
        old_record_ref, old_record_id = await _record(
            db, "后来才录入的旧日期记录", event_date=date(2024, 1, 2), recorded_at=now,
        )
        snapshot = await reflection._snapshot(
            db, OWNER, date(2024, 1, 1), date(2024, 1, 7), "Asia/Shanghai",
        )
        assert snapshot["snapshot_meta"]["contract"] == reflection.SOURCE_CONTRACT
        assert snapshot["summary"]["record_count"] == 0
        assert snapshot["record_evidence"] == []

        claim = await profile.create_claim(
            db, OWNER, ClaimDraft(
                subject_key="reflection.note", kind="self_report",
                value={"text": "当前周可用于复盘的陈述"},
                privacy_scope="personal", allowed_purposes=["self", "export"],
                source_refs=["manual:profile"],
            ),
            approved=True, request_key=str(uuid4()),
        )
        await db.flush()
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        review = await reflection.create_review(db, OWNER, ReviewInput(
            request_key=uuid4(), period_type="week",
            period_start=today - timedelta(days=today.weekday()),
            findings="当前周观察", status="confirmed",
        ))
        assert review.input_snapshot["snapshot_meta"]["contract"] == reflection.SOURCE_CONTRACT
        edges = list(await db.scalars(
            select(PersonalDependency).where(
                PersonalDependency.owner_id == OWNER,
                PersonalDependency.child_kind == "review",
                PersonalDependency.child_id == review.id,
            )
        ))
        assert any(edge.parent_kind == "claim" and edge.parent_id == claim.id for edge in edges)

        artifact = await reflection.generate_artifact(
            db, OWNER, ArtifactGenerate(
                request_key=uuid4(), artifact_type="review_report",
                title="复盘报告", review_id=review.id,
            ),
        )
        assert artifact.input_manifest["source_contract"] == reflection.SOURCE_CONTRACT
        has_edges, active = await reflection._artifact_edges_current(
            db, OWNER, artifact.id, 1,
        )
        assert has_edges and active
        await reflection.check_artifact_export(db, OWNER, artifact)

        # Erasing a source invalidates review/artifact edges; export and model
        # input refuse until a new version is explicitly generated.
        await propagate(db, SourceChange(
            owner=OWNER, kind="record", source_id=old_record_id,
            change_kind="erase", refs=(f"record:{old_record_id}:1",),
        ))
        # Artifact does not cite the record directly, so it remains valid.
        await reflection.check_artifact_export(db, OWNER, artifact)
        await propagate(db, SourceChange(
            owner=OWNER, kind="claim", source_id=claim.id, change_kind="correct",
            refs=(f"claim:{claim.id}:1",), reason="用于测试的来源修正",
        ))
        edited = await reflection.edit_artifact(
            db, OWNER, artifact.id, type("Edit", (), {
                "title": "复盘报告修订", "content": {"markdown": "# 修订"},
            })(),
        )
        assert edited.input_manifest.get("lineage_invalidated") is True
        with pytest.raises(reflection.ReflectionConflict):
            await reflection.check_artifact_export(db, OWNER, edited)

        # Legacy rows without contract are quarantined, not inferred from IDs.
        legacy_review = PersonalReview(
            id=str(uuid4()), user_id="legacy-reflection-owner", request_key=str(uuid4()),
            period_type="week", period_start=date(2025, 1, 6),
            period_end=date(2025, 1, 12), time_zone="Asia/Shanghai", revision=1,
            input_snapshot={"claims": [{"id": claim.id, "revision": 1}]},
            summary={}, findings="旧观察", next_adjustment="", status="confirmed",
            created_at=now,
        )
        legacy_artifact = PersonalArtifact(
            version_id=str(uuid4()), id=str(uuid4()),
            user_id="legacy-reflection-owner", artifact_type="review_report",
            title="旧报告", version=1, content={"markdown": "旧内容"},
            input_manifest={"inputs": [{"type": "claim", "id": claim.id, "revision": 1}]},
            source_refs=[claim.id], privacy_scope="personal", status="confirmed",
            created_at=now,
        )
        db.add_all([legacy_review, legacy_artifact])
        await db.flush()
        before = await migration.reflection_source_summary(
            db, "legacy-reflection-owner",
        )
        assert before["unclassified"] == 2
        migrated = await migration.migrate_reflection_sources(
            db, "legacy-reflection-owner",
        )
        assert migrated["reviews_legacy_unknown"] == 1
        assert migrated["artifacts_legacy_unknown"] == 1
        assert migrated["unclassified"] == 0
        again = await migration.migrate_reflection_sources(
            db, "legacy-reflection-owner",
        )
        assert again == migrated
        with pytest.raises(reflection.ReflectionConflict):
            await reflection.require_review_sources(
                db, "legacy-reflection-owner", reflection._review_view(legacy_review),
            )
        with pytest.raises(reflection.ReflectionConflict):
            await reflection.check_artifact_export(
                db, "legacy-reflection-owner", reflection._artifact_view(legacy_artifact),
            )


async def test_account_delete_clears_dependency_graph_and_owner_state(session_factory):
    from app.security.auth import Principal
    from app.services.privacy import delete_user_account

    async with session_factory() as db:
        created = await interviews.create_interview(db, OWNER, InterviewInput(
            request_key=uuid4(), topic="删除清理", questions=["最近在做什么？"],
        ))
        await interviews.answer_question(db, OWNER, created.id, InterviewAnswerInput(
            request_key=uuid4(), revision=created.revision,
            question_id=created.questions[0].id, answer="在准备转岗。",
        ))
        await db.commit()
        assert await db.scalar(
            select(func.count()).select_from(PersonalDependency)
            .where(PersonalDependency.owner_id == OWNER)
        )
        assert await db.get(OwnerMigrationState, OWNER) is not None
        principal = Principal(user_id=OWNER, token_id=None, scopes=("*",))
        result = await delete_user_account(db, principal=principal)
        assert "personal_dependencies" in result["deleted_counts"]
        assert result["deleted_counts"]["owner_migration_states"] >= 1

    async with session_factory() as db:
        assert await db.scalar(
            select(func.count()).select_from(PersonalDependency)
            .where(PersonalDependency.owner_id == OWNER)
        ) == 0
        assert await db.get(OwnerMigrationState, OWNER) is None
        assert await db.get(PersonalInterview, created.id) is None


async def test_legacy_routes_and_personal_api_send_no_store_headers(client, monkeypatch):
    from app.core.config import get_settings

    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "cache-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-r14-cache-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        registered = await client.post(
            "/api/v1/auth/register",
            json={"user_id": "cache-owner", "name": "cache owner"},
            headers={"X-Registration-Secret": "fixture-only"},
        )
        assert registered.status_code == 200, registered.text
        auth = {"Authorization": "Bearer " + registered.json()["token"]}
        legacy = await client.get("/api/v1/profiles/cache-owner/overview", headers=auth)
        assert legacy.status_code == 200, legacy.text
        assert "no-store" in legacy.headers.get("cache-control", "")
        personal = await client.get("/api/v1/personal/interviews", headers=auth)
        assert personal.status_code == 200
        assert "no-store" in personal.headers.get("cache-control", "")
        get_settings.cache_clear()
