"""Round-7 regressions: K12 privacy erasure reaches every derived copy.

A source erasure must not stop at FindingVersion.statement. The same private
text can survive in finding limitation/scope, generated Claim fragments, frozen
L3 Job snapshots, Agent run payloads/messages, review snapshots, artifacts and
recoverable model tasks. This test walks the real source-change path and
asserts each copy is tombstoned (or revoked) while independent manual data stays.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import undefer

from app.models.agent import AgentMessage, AgentSession
from app.models.intelligence_job import IntelligenceJob, IntelligenceUnit
from app.models.personal_finding import FindingCitation, PersonalFindingVersion
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.models.personal_reflection import PersonalArtifact, PersonalReview
from app.models.run import AgentRun
from app.services import personal_profile as profile
from app.services import personal_record as records
from app.services.intelligence import adoption, source_changes
from app.services.intelligence import findings as kernel

pytestmark = pytest.mark.asyncio
OWNER = "round7-erasure-owner"
NOW = datetime.now(UTC)


def _target() -> dict:
    return {
        "provider": "local", "model": "r7-model",
        "endpoint": "http://127.0.0.1:9/v1/chat/completions",
        "max_output_tokens": 512,
    }


async def test_erasure_purges_every_derived_copy(session_factory):
    async with session_factory.begin() as db:
        # 1. Authoritative source + derived finding with generated limitation.
        text = "私人原文：我晚上总是焦虑"
        record = await records.create_record(
            db, OWNER, str(uuid4()), records.RecordInput(body=text),
        )
        rid = str(record.id)
        ref = {
            "kind": "record", "source_id": rid, "source_version": "1",
            "span_start": 0, "span_end": len(text),
            "span_hash": kernel.source_refs.span_hash(text, 0, len(text)),
            "subject": "self", "role": "support", "category": "self_report",
            "modality": "assertion",
        }
        made = await kernel.create(
            db, OWNER, refs=[ref], statement="我晚上容易焦虑",
            category="self_report", modality="assertion", quality_state="validated",
        )
        finding_id = made["finding_id"]
        version = await db.get(
            PersonalFindingVersion, (finding_id, made["revision"]),
        )
        version.limitation = "仅基于晚间记录，可能提到焦虑细节"
        version.scene_scope = "晚上独处时"
        await db.flush()

        # 2. Real confirmation projects a derived Claim fragment.
        confirmed = await adoption.confirm_finding(
            db, OWNER, request_key=str(uuid4()), finding_id=finding_id,
            expected_finding_revision=made["revision"],
            expected_statement_hash=made["statement_hash"],
            decision="confirm", approved_statement="我晚上容易焦虑",
            applicability="current", date_precision="day",
            purposes=["self"], privacy_scope="personal",
        )
        claim_id = confirmed["claim_id"]
        claim_version = confirmed["claim_version"]

        # 3. Independent manual fragment must survive untouched.
        manual = await profile.create_claim(db, OWNER, {
            "subject_key": "custom.manual.independent",
            "kind": "self_report",
            "value": {"text": "我独立确认的事实"},
            "source_refs": ["manual:profile"],
        }, approved=True)

        # 4. Frozen L3 Job snapshot that contains the finding body.
        job = IntelligenceJob(
            id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
            fingerprint="f" * 64, authorization_fingerprint="f" * 64,
            level="L3", operation="synthesis", mode="synthesis", purpose="self",
            target_fingerprint="r" * 64,
            target_snapshot={
                "target_refs": [],
                "synthesis": {
                    "topic_id": str(uuid4()),
                    "findings": [{
                        "finding_id": finding_id,
                        "revision": made["revision"],
                        "statement": "我晚上容易焦虑",
                        "limitation": "仅基于晚间记录，可能提到焦虑细节",
                        "scope": "晚上独处时",
                        "status": "confirmed",
                    }],
                    "support_ids": [], "counter_ids": [],
                },
                "payload_digest": "d" * 64,
            },
            manifest_hash="m" * 64, execution_state="queued",
            review_state="none", billing_state="available", revision=1,
            budget=4000, created_at=NOW,
        )
        db.add(job)
        unit = IntelligenceUnit(
            id=str(uuid4()), job_id=job.id, user_id=OWNER, position=0,
            stage="synthesize", authorized_revision=1, target_refs=[],
            context_refs=[], context_hash="c" * 64, coverage_key="k" * 64,
            status="queued", fence="", created_at=NOW,
        )
        db.add(unit)

        # 5. Agent run that selected the claim and stored the snapshot.
        session = AgentSession(id=str(uuid4()), user_id=OWNER, title="会话")
        run_id = str(uuid4())
        run = AgentRun(
            id=run_id, user_id=OWNER, operation="chat", executor_kind="agent",
            session_id=session.id, request_key=str(uuid4()),
            request_hash="h" * 64, status="succeeded",
            payload={
                "personal_snapshot": {"claims": [{"id": claim_id, "text": "我晚上容易焦虑"}]},
                "personal_selection": {"claim_ids": [claim_id]},
                "personal_history_confined": True,
            },
            result={"answer": "我晚上容易焦虑"},
        )
        message = AgentMessage(
            id=str(uuid4()), session_id=session.id, user_id=OWNER, run_id=run_id,
            role="assistant", content="我注意到你晚上容易焦虑", message_seq=1,
        )
        db.add_all([session, run, message])

        # 6. Review snapshot and generated artifact that cite the source/claim.
        review = PersonalReview(
            id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
            period_type="week", period_start=date(2026, 12, 7),
            period_end=date(2026, 12, 13), time_zone="Asia/Shanghai",
            revision=1,
            input_snapshot={
                "record_evidence": [{"id": rid, "revision": 1}],
                "claims": [{"id": claim_id, "value": {"text": "我晚上容易焦虑"}}],
            },
            summary={"claim_count": 1}, findings="我晚上容易焦虑",
            next_adjustment="睡前放松", status="completed", created_at=NOW,
        )
        artifact = PersonalArtifact(
            version_id=str(uuid4()), id=str(uuid4()), user_id=OWNER,
            artifact_type="review_summary", title="复盘摘要", version=1,
            content={"text": "我晚上容易焦虑"},
            input_manifest={"review_id": review.id},
            source_refs=[claim_id], privacy_scope="personal",
            status="active", created_at=NOW,
        )
        db.add_all([review, artifact])
        await db.flush()

        # 7. Real source-change erase.
        result = await source_changes.propagate(db, source_changes.SourceChange(
            owner=OWNER, kind="record", source_id=rid, change_kind="erase",
            refs=(f"record:{rid}:1",), reason="用户撤回",
        ))
        await db.flush()

        # FindingVersion: statement + limitation + scope all tombstoned.
        version = await db.get(
            PersonalFindingVersion, (finding_id, made["revision"]), populate_existing=True,
        )
        assert version.statement == kernel.ERASED_STATEMENT
        assert version.limitation is None
        assert version.scene_scope is None
        assert result["finding_bodies_erased"] >= 1

        # Derived Claim fragment: closed and body tombstoned (value + excerpt).
        claim_version_row = await db.get(
            PersonalClaimVersion, (claim_id, claim_version), populate_existing=True,
        )
        claim = await db.get(PersonalClaim, claim_id, populate_existing=True)
        assert claim_version_row.known_to is not None
        assert claim_version_row.value == {"text": profile.ERASED_CLAIM}
        assert claim_version_row.context_excerpt == profile.ERASED_CLAIM
        assert claim.deleted_at is not None
        assert claim_version_row.provenance == "model_derived"

        # Independent manual claim is neither closed nor redacted.
        manual_claim = await db.get(PersonalClaim, manual.id, populate_existing=True)
        manual_version = await db.get(
            PersonalClaimVersion, (manual.id, manual.version_revision),
            populate_existing=True,
        )
        assert manual_claim.deleted_at is None
        assert manual_version.known_to is None
        assert manual_version.value == {"text": "我独立确认的事实"}

        # Frozen job snapshot: text purged; refs/digest kept; job revoked.
        job = await db.get(IntelligenceJob, job.id, populate_existing=True)
        frozen = job.target_snapshot["synthesis"]["findings"][0]
        assert frozen["statement"] == "[已按隐私请求擦除]"
        assert frozen["limitation"] is None
        assert frozen["scope"] is None
        assert frozen["finding_id"] == finding_id
        assert job.target_snapshot["synthesis"]["support_ids"] == []
        assert job.target_snapshot["payload_digest"] == "d" * 64
        assert job.execution_state == "needs_reauthorize"
        unit = await db.get(IntelligenceUnit, unit.id, populate_existing=True)
        assert unit.status == "superseded"
        assert result["job_snapshots"]["revoked"] == 1

        # Agent run payload/result/messages redacted.
        run = await db.scalar(
            select(AgentRun).options(undefer(AgentRun.payload))
            .where(AgentRun.id == run_id)
            .execution_options(populate_existing=True)
        )
        assert run.payload == {
            "personal_snapshot": "redacted", "personal_history_confined": True,
        }
        assert run.result is None
        message = await db.get(AgentMessage, message.id, populate_existing=True)
        assert message.content == "[内容已随关联个人资料清除]"

        # Review and artifact purged as a whole.
        review = await db.get(PersonalReview, review.id, populate_existing=True)
        assert review.deleted_at is not None
        assert review.input_snapshot == {}
        assert review.summary == {}
        assert review.findings == ""
        assert review.next_adjustment == ""
        artifact = await db.get(PersonalArtifact, artifact.version_id, populate_existing=True)
        assert artifact.deleted_at is not None
        assert artifact.title == ""
        assert artifact.content == {}
        assert artifact.source_refs == []

        # Export cannot resurrect the erased text through a changed status.
        from app.services import privacy

        exported = await privacy.export_intelligence_data(db, OWNER)
        exported_bodies = [
            row["statement"] for row in exported["finding_versions"]
            if row["finding_id"] == finding_id
        ]
        assert all(body == kernel.ERASED_STATEMENT for body in exported_bodies)
        assert "我晚上容易焦虑" not in str(exported)


async def test_unrelated_job_and_claim_stay_intact(session_factory):
    """Scope is exact: an unrelated finding/job is not touched by another erase."""
    async with session_factory.begin() as db:
        record = await records.create_record(
            db, OWNER, str(uuid4()), records.RecordInput(body="无关记录"),
        )
        rid = str(record.id)
        text = "无关记录"
        ref = {
            "kind": "record", "source_id": rid, "source_version": "1",
            "span_start": 0, "span_end": len(text),
            "span_hash": kernel.source_refs.span_hash(text, 0, len(text)),
            "subject": "self", "role": "support",
        }
        made = await kernel.create(
            db, OWNER, refs=[ref], statement="无关候选", category="self_report",
        )
        job = IntelligenceJob(
            id=str(uuid4()), user_id=OWNER, request_key=str(uuid4()),
            fingerprint="f" * 64, authorization_fingerprint="f" * 64,
            level="L3", operation="synthesis", mode="synthesis", purpose="self",
            target_fingerprint="r" * 64,
            target_snapshot={"target_refs": [], "synthesis": {
                "findings": [{
                    "finding_id": made["finding_id"], "revision": made["revision"],
                    "statement": "无关候选", "limitation": None, "scope": None,
                }],
            }},
            manifest_hash="m" * 64, execution_state="queued",
            review_state="none", billing_state="available", revision=1,
            budget=4000, created_at=NOW,
        )
        db.add(job)
        await db.flush()
        # Erase a DIFFERENT finding by propagating an unrelated source change.
        other = str(uuid4())
        result = await source_changes.propagate(db, source_changes.SourceChange(
            owner=OWNER, kind="record", source_id=other, change_kind="erase",
            refs=(f"record:{other}:1",),
        ))
        await db.flush()
        job = await db.get(IntelligenceJob, job.id, populate_existing=True)
        assert job.target_snapshot["synthesis"]["findings"][0]["statement"] == "无关候选"
        assert job.execution_state == "queued"
        assert result["job_snapshots"] == {"jobs": 0, "revoked": 0}
        # The live finding itself only had one source (the unrelated `other`
        # record never cited it), so it is unaffected.
        row = await db.scalar(
            select(PersonalFindingVersion).where(
                PersonalFindingVersion.finding_id == made["finding_id"]
            )
        )
        assert row.statement == "无关候选"


async def test_chat_message_erasure_clears_mixed_finding_and_claim(session_factory):
    """A forgotten chat message purges mixed-support Finding/Claim bodies (K12).

    Identity reclassification keeps invalidate-only semantics; only a real
    message removal (``erase=True``) wipes derived text.
    """
    from app.services import chat_analysis

    async with session_factory.begin() as db:
        text = "聊天里的私密原文"
        record = await records.create_record(
            db, OWNER, str(uuid4()), records.RecordInput(body=text),
        )
        rid = str(record.id)
        ref = {
            "kind": "record", "source_id": rid, "source_version": "1",
            "span_start": 0, "span_end": len(text),
            "span_hash": kernel.source_refs.span_hash(text, 0, len(text)),
            "subject": "self", "role": "support",
        }
        made = await kernel.create(
            db, OWNER, refs=[ref], statement="综合陈述",
            category="self_report", quality_state="validated",
        )
        finding_id, revision = made["finding_id"], made["revision"]
        message_id = str(uuid4())
        version = await db.get(PersonalFindingVersion, (finding_id, revision))
        version.limitation = "混合来源生成"
        version.scene_scope = "聊天场景"
        await db.flush()
        confirmed = await adoption.confirm_finding(
            db, OWNER, request_key=str(uuid4()), finding_id=finding_id,
            expected_finding_revision=revision,
            expected_statement_hash=made["statement_hash"],
            decision="confirm", approved_statement="综合陈述",
            applicability="current", date_precision="day",
            purposes=["self"], privacy_scope="personal",
        )
        claim_id, claim_version = confirmed["claim_id"], confirmed["claim_version"]
        # A second, chat-message citation makes this a mixed-support finding.
        db.add(FindingCitation(
            id=str(uuid4()), user_id=OWNER, finding_id=finding_id,
            finding_revision=revision, source_kind="chat_message",
            source_id=message_id, source_version="1", origin_hint=None,
            span_start=0, span_end=len(text),
            span_hash=kernel.source_refs.span_hash(text, 0, len(text)),
            subject="self", role="support", identity_revision=None,
            observed_at=None, ref_key="chat:" + message_id, state="active",
        ))
        await db.flush()

        # Identity reclassification path: no body wipe.
        await chat_analysis.invalidate_messages(
            db, OWNER, [message_id], "发送者身份已更正",
        )
        await db.flush()
        version = await db.get(
            PersonalFindingVersion, (finding_id, revision), populate_existing=True,
        )
        assert version.statement == "综合陈述"

        # Real removal path: mixed-support body and projected claim wiped.
        other_message = str(uuid4())
        db.add(FindingCitation(
            id=str(uuid4()), user_id=OWNER, finding_id=finding_id,
            finding_revision=revision, source_kind="chat_message",
            source_id=other_message, source_version="1", origin_hint=None,
            span_start=0, span_end=len(text),
            span_hash=kernel.source_refs.span_hash(text, 0, len(text)),
            subject="self", role="support", identity_revision=None,
            observed_at=None, ref_key="chat:" + other_message, state="active",
        ))
        await db.flush()
        await chat_analysis.invalidate_messages(
            db, OWNER, [other_message], "消息已忘记或删除", erase=True,
        )
        await db.flush()
        version = await db.get(
            PersonalFindingVersion, (finding_id, revision), populate_existing=True,
        )
        assert version.statement == kernel.ERASED_STATEMENT
        assert version.limitation is None
        assert version.scene_scope is None
        claim_version_row = await db.get(
            PersonalClaimVersion, (claim_id, claim_version), populate_existing=True,
        )
        assert claim_version_row.known_to is not None
        assert claim_version_row.value == {"text": profile.ERASED_CLAIM}
        assert claim_version_row.context_excerpt == profile.ERASED_CLAIM

