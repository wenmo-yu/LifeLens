"""S8 统一架构收敛反例：先失败，再按共享契约修复。"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.models.chat_archive import (
    ChatAnalysisCoverage,
    ChatAnalysisJob,
    ChatAnalysisJobSession,
    ChatAnalysisRun,
    ChatAnalysisRunInsight,
    ChatArchiveMessage,
    ChatArchiveSession,
    ChatInsight,
    ChatInsightCitation,
)
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion

pytestmark = pytest.mark.asyncio

CSV = (
    "conversation_id,title,kind,message_id,sender_id,occurred_at,message_type,text\n"
    "a,会话甲,direct,same,self,2026-06-20T09:00:00+08:00,text,我更喜欢上午整理结构。\n"
    "b,会话乙,direct,same,self,2026-06-20T09:05:00+08:00,text,我对天文摄影很感兴趣。\n"
)


@pytest.fixture(autouse=True)
def private_workspace(monkeypatch):
    with monkeypatch.context() as env:
        for key, value in {
            "AUTH_MODE": "required",
            "PERSONAL_WORKSPACE_ENABLED": "true",
            "AUTH_TOKEN_PEPPER": "s8-convergence-pepper",
            "AUTH_REGISTRATION_SECRET": "fixture-only",
            "AUTH_REGISTRATION_ENABLED": "true",
            "AI_PROVIDER": "local",
            "AI_BASE_URL": "http://127.0.0.1:9/v1",
            "AI_MODEL": "synthetic-fixture",
        }.items():
            env.setenv(key, value)
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


def _stamp():
    return datetime.now(UTC)


def _session(owner, key="s1"):
    return ChatArchiveSession(
        id=str(uuid4()),
        user_id=owner,
        account="s8",
        source_key=key,
        title="会话",
        kind="direct",
        platform="wechat",
        participants={"self": "本人"},
        self_sender="self",
        identity_revision=1,
        revision=1,
    )


def _message(session, text="我更喜欢上午整理结构。", source_key=None):
    return ChatArchiveMessage(
        id=str(uuid4()),
        session_id=session.id,
        source_key=source_key or str(uuid4()),
        sender="self",
        sender_name="本人",
        occurred_at=datetime(2026, 6, 20, tzinfo=UTC),
        text=text,
        kind="text",
        stable_id=True,
        content_hash=str(uuid4()),
        forgotten=False,
    )


def _claim(owner, subject="s8-convergence"):
    return PersonalClaim(
        id=str(uuid4()),
        user_id=owner,
        request_key=str(uuid4()),
        subject_key=subject,
        kind="preference",
        privacy_scope="personal",
        allowed_purposes=["self", "planning"],
        revision=1,
        created_at=_stamp(),
    )


def _version(claim, status="confirmed", text="我喜欢上午处理复杂事情。"):
    return PersonalClaimVersion(
        claim_id=claim.id,
        revision=1,
        user_id=claim.user_id,
        subject_key=claim.subject_key,
        value={"text": text},
        valid_from=None,
        valid_to=None,
        date_precision="unknown",
        known_from=_stamp(),
        known_to=None,
        recorded_at=_stamp(),
        approval_status=status,
        source_refs=[f"chat-insight:{uuid4()}"],
        supersedes_id=None,
        context_excerpt=text,
    )


async def _insight(db, owner, message, *, status="needs_review", start=0, topic="topic"):
    row = ChatInsight(
        id=str(uuid4()),
        user_id=owner,
        run_id=str(uuid4()),
        identity=str(uuid4()),
        kind="preference",
        topic_key=topic,
        stance="positive",
        statement=message.text,
        limitation="",
        status=status,
        level="self_report",
        revision=1,
        evidence_revision=1,
        history=[],
        created_at=_stamp(),
    )
    db.add(row)
    await db.flush()
    db.add(
        ChatInsightCitation(
            insight_id=row.id,
            message_id=message.id,
            start=start,
            end=len(message.text),
            role="support",
        )
    )
    await db.flush()
    return row


async def test_coverage_identity_binds_model_context_and_identity(session_factory):
    from app.services import chat_analysis

    key1 = chat_analysis.coverage_identity(
        "u", "m1", "hash1", 1, "extract", "policy1", "model/a", "ctx1"
    )
    assert key1 == chat_analysis.coverage_identity(
        "u", "m1", "hash1", 1, "extract", "policy1", "model/a", "ctx1"
    )
    for index, value in enumerate(("hash2", 2, "policy2", "model/b", "ctx2")):
        args = ["u", "m1", "hash1", 1, "extract", "policy1", "model/a", "ctx1"]
        args[2 + index] = value
        assert chat_analysis.coverage_identity(*args) != key1


async def test_coverage_receipt_updates_current_status_and_keeps_attempt(session_factory):
    from app.services import chat_analysis

    async with session_factory() as db:
        owner = "s8-cov"
        session = _session(owner)
        db.add(session)
        message = _message(session)
        db.add(message)
        await db.flush()
        key = chat_analysis.coverage_identity(
            owner, message.id, message.content_hash, 1, "extract", "p1", "m1", "ctx"
        )
        db.add(
            ChatAnalysisCoverage(
                id=str(uuid4()),
                user_id=owner,
                coverage_key=key,
                session_id=session.id,
                message_id=message.id,
                content_hash=message.content_hash,
                identity_revision=1,
                analysis_type="extract",
                policy_version="p1",
                model_identity="m1",
                context_hash="ctx",
                status="failed",
                run_id=str(uuid4()),
                shard_id=0,
                created_at=_stamp(),
            )
        )
        await db.flush()
        await chat_analysis.write_coverage_receipt(
            db, owner, message.id, key, "completed", attempt_id=str(uuid4())
        )
        row = await db.scalar(
            __import__("sqlalchemy")
            .select(ChatAnalysisCoverage)
            .where(ChatAnalysisCoverage.coverage_key == key)
        )
        assert row.status == "completed" and row.attempt_id


async def test_no_candidate_coverage_invalidation_without_insight(session_factory):
    from app.services import chat_analysis

    async with session_factory() as db:
        owner = "s8-nocand"
        session = _session(owner)
        db.add(session)
        message = _message(session)
        db.add(message)
        run = ChatAnalysisRun(
            id=str(uuid4()),
            user_id=owner,
            token_id=None,
            job_id=None,
            session_id=session.id,
            request_key=str(uuid4()),
            fingerprint=str(uuid4()),
            target={},
            selection={},
            status="queued",
            expires_at=_stamp(),
            created_at=_stamp(),
            budget=4000,
            charged=0,
            prompt_tokens=0,
            completion_tokens=0,
            unknown_usage=0,
            shard_count=1,
        )
        db.add(run)
        await db.flush()
        db.add(
            ChatAnalysisCoverage(
                id=str(uuid4()),
                user_id=owner,
                coverage_key=str(uuid4()),
                session_id=session.id,
                message_id=message.id,
                content_hash=message.content_hash,
                identity_revision=1,
                analysis_type="extract",
                policy_version="p1",
                model_identity="m1",
                context_hash="ctx",
                status="no_candidate",
                run_id=run.id,
                shard_id=0,
                created_at=_stamp(),
            )
        )
        await chat_analysis.invalidate_messages(db, owner, [message.id], "证据撤回")
        row = await db.scalar(
            __import__("sqlalchemy")
            .select(ChatAnalysisCoverage)
            .where(ChatAnalysisCoverage.message_id == message.id)
        )
        assert row.status == "stale"
        await db.refresh(run)
        assert run.status in ("stale", "cancelled", "partial_failed")


async def test_job_view_counts_real_sessions_and_separates_states(session_factory):
    from app.services import chat_analysis

    async with session_factory() as db:
        owner = "s8-jobview"
        job = ChatAnalysisJob(
            id=str(uuid4()),
            user_id=owner,
            request_key=str(uuid4()),
            selection={},
            fingerprint=str(uuid4()),
            target={},
            policy_version="p1",
            purpose="分析",
            token_id=None,
            status="queued",
            revision=1,
            total_budget=12000,
            reserved=0,
            charged=0,
            usage_unknown=0,
            expires_at=_stamp(),
            created_at=_stamp(),
        )
        db.add(job)
        await db.flush()
        states = ("queued", "running", "completed", "waiting_review", "paused")
        for index, state in enumerate(states):
            session = _session(owner, f"s{index}")
            db.add(session)
            await db.flush()
            run = ChatAnalysisRun(
                id=str(uuid4()),
                user_id=owner,
                token_id=None,
                job_id=job.id,
                session_id=session.id,
                request_key=str(uuid4()),
                fingerprint=str(uuid4()),
                target={},
                selection={},
                status=state,
                expires_at=_stamp(),
                created_at=_stamp(),
                budget=2000,
                charged=0,
                prompt_tokens=0,
                completion_tokens=0,
                unknown_usage=0,
                shard_count=1,
            )
            db.add(run)
            await db.flush()
            db.add(
                ChatAnalysisJobSession(
                    job_id=job.id,
                    session_id=session.id,
                    child_run_id=run.id,
                    revision=1,
                    identity_revision=1,
                    counts={},
                    allocation=2000,
                )
            )
        await db.flush()
        view = await chat_analysis.job_view(db, job)
        assert view["sessions"] == len(states)
        assert view["execution_status"] == "running"
        assert view["review_status"] == "pending"
        assert "pause" in view["allowed_actions"]


async def test_control_job_leaves_terminal_children_untouched(session_factory):
    from app.services import chat_analysis

    async with session_factory() as db:
        owner = "s8-control"
        job = ChatAnalysisJob(
            id=str(uuid4()),
            user_id=owner,
            request_key=str(uuid4()),
            selection={},
            fingerprint=str(uuid4()),
            target={},
            policy_version="p1",
            purpose="分析",
            token_id=None,
            status="queued",
            revision=1,
            total_budget=8000,
            reserved=0,
            charged=0,
            usage_unknown=0,
            expires_at=_stamp(),
            created_at=_stamp(),
        )
        db.add(job)
        await db.flush()
        runs = []
        for index, state in enumerate(("completed", "running")):
            session = _session(owner, f"c{index}")
            db.add(session)
            await db.flush()
            run = ChatAnalysisRun(
                id=str(uuid4()),
                user_id=owner,
                token_id=None,
                job_id=job.id,
                session_id=session.id,
                request_key=str(uuid4()),
                fingerprint=str(uuid4()),
                target={},
                selection={},
                status=state,
                expires_at=_stamp(),
                created_at=_stamp(),
                budget=2000,
                charged=0,
                prompt_tokens=0,
                completion_tokens=0,
                unknown_usage=0,
                shard_count=1,
            )
            db.add(run)
            await db.flush()
            db.add(
                ChatAnalysisJobSession(
                    job_id=job.id,
                    session_id=session.id,
                    child_run_id=run.id,
                    revision=1,
                    identity_revision=1,
                    counts={},
                    allocation=2000,
                )
            )
            runs.append(run)
        from app.security.auth import Principal

        actor = Principal(user_id=owner, token_id=None, scopes=())
        result = await chat_analysis.control_job(db, actor, job.id, "pause")
        await db.refresh(runs[0])
        await db.refresh(runs[1])
        assert runs[0].status == "completed"
        assert runs[1].status == "paused"
        assert result["actions"][runs[0].id] == "skipped_terminal"


async def test_finish_uses_run_insight_relation(session_factory):
    from app.services import chat_analysis

    async with session_factory() as db:
        owner = "s8-finish"
        session = _session(owner)
        db.add(session)
        message = _message(session)
        db.add(message)
        run = ChatAnalysisRun(
            id=str(uuid4()),
            user_id=owner,
            token_id=None,
            job_id=None,
            session_id=session.id,
            request_key=str(uuid4()),
            fingerprint=str(uuid4()),
            target={},
            selection={},
            status="running",
            expires_at=_stamp(),
            created_at=_stamp(),
            budget=4000,
            charged=0,
            prompt_tokens=0,
            completion_tokens=0,
            unknown_usage=0,
            shard_count=1,
        )
        db.add(run)
        db.add(
            __import__("app.models.chat_archive", fromlist=["ChatAnalysisShard"]).ChatAnalysisShard(
                run_id=run.id,
                position=0,
                message_ids=[message.id],
                stage="extract",
                payload_hash="p",
                reserve=2000,
                status="completed",
                attempts=1,
            )
        )
        await db.flush()
        legacy = await _insight(db, owner, message, status="needs_review")
        legacy.run_id = str(uuid4())
        current = await _insight(db, owner, message, status="needs_review")
        db.add(
            ChatAnalysisRunInsight(
                run_id=run.id,
                insight_id=current.id,
                effect="created",
                insight_revision=1,
                review_needed=True,
            )
        )
        await db.flush()
        await chat_analysis._finish(db, run)
        await db.refresh(run)
        assert run.status == "waiting_review"
        view = await chat_analysis.run_view(db, run)
        assert view["review_status"] == "pending"
        assert view["insight_ids"] == [current.id]


async def test_evidence_policy_rejects_pending_and_uses_precise_span(session_factory):
    from app.schemas.personal_evidence import EvidenceRef, EvidenceUse
    from app.services import personal_evidence_policy as policy

    async with session_factory() as db:
        owner = "s8-evidence"
        session = _session(owner)
        db.add(session)
        message = _message(session, "我更喜欢上午整理结构。")
        db.add(message)
        insight = await _insight(db, owner, message, status="needs_review", start=2)
        ref = EvidenceRef(
            kind="chat_insight",
            source_id=insight.id,
            source_version="1",
            span_start=2,
            span_end=len(message.text),
            span_hash="x",
            subject="self",
        )
        review = await policy.resolve_ref(db, owner, ref, EvidenceUse(action="review_evidence"))
        assert review["allowed"] and review["excerpt"] == message.text[2:]
        model = await policy.resolve_ref(
            db, owner, ref, EvidenceUse(action="model_self_evidence", purpose="self")
        )
        assert not model["allowed"] and model["reason_code"] == "status_not_confirmed"


async def test_claim_evidence_reads_context_excerpt(session_factory):
    from app.schemas.personal_evidence import EvidenceRef, EvidenceUse
    from app.services import personal_evidence_policy as policy

    async with session_factory() as db:
        owner = "s8-claim-evidence"
        claim = _claim(owner)
        db.add(claim)
        db.add(_version(claim))
        await db.flush()
        result = await policy.resolve_ref(
            db,
            owner,
            EvidenceRef(kind="claim", source_id=claim.id, source_version="1"),
            EvidenceUse(action="assistant", purpose="self"),
        )
        assert result["allowed"] and result["excerpt"] == "我喜欢上午处理复杂事情。"
        assert result["source_version"] == "1"


async def test_dependency_invalidation_blocks_consumers(session_factory):
    from app.services import personal_dependency as dependency

    async with session_factory() as db:
        owner = "s8-dependency"
        await dependency.register(
            db, owner, "chat_insight", "i1", 1, "claim", "c1", 1, "claim_projection"
        )
        assert await dependency.active(db, owner, "claim", "c1")
        await dependency.invalidate(db, owner, "chat_insight", "i1", "来源撤回")
        assert not await dependency.active(db, owner, "claim", "c1")


async def test_import_job_keeps_same_source_key_in_two_sessions(session_factory):
    from app.services import chat_archive as chats

    async with session_factory() as db:
        owner = "s8-import"
        import io

        result = await chats.create_import_job(
            db,
            owner,
            "多会话",
            "Asia/Shanghai",
            str(uuid4()),
            [("chat.csv", io.BytesIO(CSV.encode()))],
            "导入",
        )
        rows = await chats.staged_page(db, owner, result["id"], 0, 100)
        assert rows["total"] == 2
        assert len({item["session_key"] for item in rows["items"]}) == 2


async def test_import_job_preview_and_commit_publish_atomically(session_factory):
    from app.services import chat_archive as chats

    async with session_factory() as db:
        owner = "s8-publish"
        import io

        job = await chats.create_import_job(
            db,
            owner,
            "多会话",
            "Asia/Shanghai",
            str(uuid4()),
            [("chat.csv", io.BytesIO(CSV.encode()))],
            "导入",
        )
        staged = await chats.staged_page(db, owner, job["id"], 0, 100)
        keys = sorted({item["session_key"] for item in staged["items"]})
        preview = await chats.preview_import_selection(
            db,
            owner,
            job["id"],
            {"sessions": keys, "selves": {key: "self" for key in keys}},
        )
        assert preview["selected"] == 2
        committed = await chats.commit_import_selection(
            db, owner, job["id"], preview["fingerprint"], str(uuid4())
        )
        assert committed["batch_id"]
        from sqlalchemy import func, select

        total = await db.scalar(
            select(func.count()).where(
                __import__(
                    "app.models.chat_archive", fromlist=["ChatArchiveSession"]
                ).ChatArchiveSession.user_id
                == owner
            )
        )
        assert total == 2


async def test_identity_correction_invalidates_old_derived_claims(session_factory):
    from app.services import chat_archive as chats
    from app.services import personal_profile as profile

    async with session_factory() as db:
        owner = "s8-identity"
        session = _session(owner)
        db.add(session)
        message = _message(session)
        db.add(message)
        claim = _claim(owner)
        db.add(claim)
        db.add(_version(claim))
        insight = await _insight(db, owner, message, status="confirmed")
        insight.claim_id = claim.id
        version = (
            await db.scalars(
                __import__("sqlalchemy")
                .select(PersonalClaimVersion)
                .where(PersonalClaimVersion.claim_id == claim.id)
            )
        ).first()
        version.source_refs = [f"chat-insight:{insight.id}"]
        await db.flush()
        result = await chats.confirm_participant_binding(
            db, owner, session.id, "self", "other", "用户纠正本人发送者"
        )
        await db.refresh(insight)
        assert result["affected_messages"] == 1
        assert insight.status in ("needs_revalidation", "withdrawn")
        try:
            current = await profile.read_claim(db, owner, claim.id)
        except LookupError:
            current = None
        assert current is None or current.approval_status != "confirmed"


async def test_reconfirmation_reuses_claim_entity(session_factory):
    from app.services import chat_analysis

    async with session_factory() as db:
        owner = "s8-reconfirm"
        session = _session(owner)
        db.add(session)
        message = _message(session)
        db.add(message)
        claim = _claim(owner)
        db.add(claim)
        db.add(_version(claim))
        insight = await _insight(db, owner, message, status="needs_revalidation")
        insight.claim_id = claim.id
        await db.flush()
        from app.schemas.chat_archive import InsightDecision

        await chat_analysis.decide(
            db,
            owner,
            insight.id,
            InsightDecision(
                revision=1,
                status="confirmed",
                statement=message.text,
                purposes=["self", "planning"],
            ),
        )
        versions = await db.scalars(
            __import__("sqlalchemy")
            .select(PersonalClaimVersion)
            .where(PersonalClaimVersion.claim_id == claim.id)
        )
        assert len(versions.all()) == 2
        assert insight.claim_id == claim.id


async def test_profile_cannot_confirm_claim_of_pending_chat_insight(session_factory):
    from app.services import personal_profile as profile

    async with session_factory() as db:
        owner = "s8-bypass"
        claim = _claim(owner)
        db.add(claim)
        insight = ChatInsight(
            id=str(uuid4()),
            user_id=owner,
            run_id=str(uuid4()),
            identity=str(uuid4()),
            kind="preference",
            statement="待核对",
            limitation="",
            status="needs_review",
            revision=1,
            evidence_revision=1,
            history=[],
            created_at=_stamp(),
        )
        db.add(insight)
        await db.flush()
        db.add(
            PersonalClaimVersion(
                claim_id=claim.id,
                revision=1,
                user_id=owner,
                subject_key=claim.subject_key,
                value={"text": "待核对"},
                valid_from=None,
                valid_to=None,
                date_precision="unknown",
                known_from=_stamp(),
                known_to=None,
                recorded_at=_stamp(),
                approval_status="proposed",
                source_refs=[f"chat-insight:{insight.id}"],
                supersedes_id=None,
                context_excerpt="待核对",
            )
        )
        await db.flush()
        with pytest.raises(ValueError):
            await profile.decide_claim(db, owner, claim.id, 1, "confirm")


async def test_inbox_counts_are_exact_beyond_page_size(session_factory):
    from app.services import personal_inbox

    async with session_factory() as db:
        owner = "s8-inbox"
        from datetime import UTC
        from datetime import datetime as _dt

        from app.models.personal_finding import PersonalFinding, PersonalFindingVersion

        for index in range(1005):
            fid = str(uuid4())
            db.add(
                PersonalFinding(
                    id=fid, user_id=owner, identity_key=str(uuid4()),
                    kind="atomic", current_revision=1, status="needs_review",
                    created_at=_dt.now(UTC), updated_at=_dt.now(UTC),
                )
            )
            db.add(
                PersonalFindingVersion(
                    finding_id=fid, revision=1, user_id=owner,
                    statement=f"候选 {index}", category="preference",
                    modality="assertion", known_from=_dt.now(UTC),
                    statement_hash=str(uuid4()), status_snapshot="needs_review",
                )
            )
        await db.flush()
        counts = await personal_inbox.counts(db, owner)
        assert counts["total"] == 1005
        page = await personal_inbox.page(db, owner, 1000, 20)
        assert page["total"] == 1005 and len(page["items"]) == 5


async def test_evaluation_v2_has_independent_holdout_templates():
    from app.evaluation import chat_insight_eval

    rows = chat_insight_eval.load_fixtures("v2")
    groups = {}
    for row in rows:
        groups.setdefault(row["template_key"], set()).add(row["split"])
    assert len(rows) >= 200
    assert sum(row["split"] == "holdout" for row in rows) >= 40
    assert all(len(splits) == 1 for splits in groups.values())


async def test_synthesis_keeps_exact_spans_roles_and_independent_sources(session_factory):
    from app.services import chat_insight_synthesis as synthesis

    async with session_factory() as db:
        owner = "s8-synthesis"
        messages = []
        for index, text in enumerate(("我更喜欢上午整理结构。", "上午我先整理结构再读实现。")):
            session = _session(owner, f"syn{index}")
            db.add(session)
            message = _message(session, text)
            db.add(message)
            messages.append(message)
            await _insight(db, owner, message, status="confirmed", start=1, topic="工作节奏")
        await db.flush()
        # F9: legacy rows belong to a migrated owner before new cognition can
        # be published under the unified kernel.
        from app.services.intelligence import migration

        await migration.run_upgrade(db, owner)
        result = await synthesis.synthesize_topic(db, owner, "工作节奏")
        assert result["status"] == "created"
        from app.models.personal_finding import FindingCitation
        citations = (await db.scalars(
            __import__("sqlalchemy").select(FindingCitation).where(
                FindingCitation.finding_id == result["id"]
            )
        )).all()
        assert len(citations) == 2
        assert all(0 <= item.span_start < item.span_end <= 30 for item in citations)
        assert all(item.span_hash and item.source_version for item in citations)
        again = await synthesis.synthesize_topic(db, owner, "工作节奏")
        assert again["status"] == "reused"


async def test_import_job_http_path_publishes_without_legacy_scan(client):
    result = await client.post(
        "/api/v1/auth/register",
        headers={"X-Registration-Secret": "fixture-only"},
        json={"user_id": "s8-import-http", "name": "S8 import"},
    )
    assert result.status_code == 200, result.text
    auth = {"Authorization": "Bearer " + result.json()["token"]}
    created = await client.post(
        "/api/v1/personal/conversations/import-jobs", headers=auth,
        data={"account": "组内共享", "time_zone": "Asia/Shanghai",
              "request_key": str(uuid4())},
        files={"files": ("chat.csv", CSV.encode(), "text/csv")},
    )
    assert created.status_code == 201, created.text
    identifier = created.json()["id"]
    staged = await client.get(
        f"/api/v1/personal/conversations/import-jobs/{identifier}/items", headers=auth
    )
    assert staged.status_code == 200 and staged.json()["total"] == 2
    keys = sorted({item["session_key"] for item in staged.json()["items"]})
    preview = await client.post(
        f"/api/v1/personal/conversations/import-jobs/{identifier}/preview",
        headers=auth, json={"sessions": keys, "selves": {key: "self" for key in keys}},
    )
    assert preview.status_code == 200, preview.text
    committed = await client.post(
        f"/api/v1/personal/conversations/import-jobs/{identifier}/commit",
        headers=auth,
        json={"fingerprint": preview.json()["fingerprint"], "request_key": str(uuid4())},
    )
    assert committed.status_code == 201, committed.text
    sessions = await client.get("/api/v1/personal/conversations", headers=auth)
    assert sessions.status_code == 200 and len(sessions.json()) == 2
