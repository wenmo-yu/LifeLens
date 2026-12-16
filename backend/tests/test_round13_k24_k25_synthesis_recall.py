"""Round-13 regressions: K24 L3 synthesis independence/publish revalidation and
K25 bounded local recall pool with honest scope reporting."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.evaluation import chat_insight_eval as evaluation
from app.models.chat_archive import ChatArchiveMessage, ChatArchiveSession
from app.models.personal_finding import (
    PersonalFindingVersion,
    PersonalTopic,
    TopicMembership,
)
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services.intelligence import (
    context as assistant_context,
)
from app.services.intelligence import (
    findings,
    synthesis,
)
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio
OWNER = "round13-owner"


def _target() -> dict:
    return {
        "provider": "local", "model": "r13-model",
        "endpoint": "http://127.0.0.1:9/v1", "max_output_tokens": 512,
    }


def _passing_report(target: dict) -> dict:
    return {
        "target_fingerprint": evaluation.target_fingerprint(target),
        "levels": {"L3": {
            "support": 1.0, "counter_and_scope": 1.0,
            "illegal_quotes": 0, "invalid_ids": 0, "unauthorised": 0,
            "passed": True,
        }},
    }


async def _record_ref(db, text: str, *, role: str = "support") -> dict:
    record_id = str(uuid4())
    db.add(PersonalRecord(
        id=record_id, user_id=OWNER, request_key=str(uuid4()),
        recorded_at=datetime.now(UTC), revision=1,
    ))
    db.add(PersonalRecordVersion(
        record_id=record_id, revision=1, body=text,
        event_date=date(2026, 9, 8), source_note="self_note",
    ))
    await db.flush()
    return {
        "kind": "record", "source_id": record_id, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": role,
    }


async def _chat_refs(db, *, texts: list[str], start: datetime, session_key: str | None = None):
    session = ChatArchiveSession(
        id=str(uuid4()), user_id=OWNER, account="acc",
        source_key=session_key or f"s-{uuid4()}",
        title="t", kind="direct", platform="wechat", participants={},
        self_sender="me", revision=1,
    )
    db.add(session)
    await db.flush()
    result = []
    for index, text in enumerate(texts):
        message = ChatArchiveMessage(
            id=str(uuid4()), session_id=session.id, source_key=f"m-{index}-{uuid4()}",
            sender="me", occurred_at=start + timedelta(minutes=index),
            text=text, kind="text", stable_id=True,
            content_hash=f"h-{uuid4()}", subject="self",
        )
        db.add(message)
        await db.flush()
        result.append({
            "kind": "chat_message", "source_id": message.id,
            "source_version": message.content_hash,
            "span_start": 0, "span_end": len(text),
            "span_hash": refs.span_hash(text, 0, len(text)),
            "subject": "self", "role": "support",
        })
    return result


async def _topic(db, topic_id: str, label: str = "主题") -> None:
    db.add(PersonalTopic(
        id=str(uuid4()), user_id=OWNER, topic_id=topic_id, label=label,
        aliases=[], semantic_key=None, revision=1, status="active",
        created_at=datetime.now(UTC),
    ))


async def _finding_on_topic(db, topic_id: str, refs_list: list[dict], *,
                            relation: str = "support", statement: str | None = None):
    text = statement or "综合证据陈述。"
    created = await findings.create(
        db, OWNER, refs=refs_list, statement=text,
        category="preference", modality="assertion",
    )
    db.add(TopicMembership(
        id=str(uuid4()), topic_id=topic_id,
        finding_id=created["finding_id"], finding_revision=created["revision"],
        relation=relation, stance=None, review_state="pending", revision=1,
    ))
    await db.flush()
    return created


async def test_same_logical_conversation_is_not_independent(session_factory):
    async with session_factory.begin() as db:
        start = datetime(2026, 9, 8, 9, tzinfo=UTC)
        refs_list = await _chat_refs(
            db, texts=["上午先整理结构。", "上午再读实现。"], start=start,
        )
        await _topic(db, "t-chat")
        await _finding_on_topic(db, "t-chat", refs_list)
        manifest = await synthesis.build_manifest(db, OWNER, "t-chat")
        assert len(manifest["support"]) == 2
        # Same logical session -> one origin family even with two messages.
        assert len({item["origin_group"] for item in manifest["support"]}) == 1
        assert manifest["independent"] is False

        # Two truly separate sessions an hour+ apart are independent.
        separate_a = await _chat_refs(
            db, texts=["早上适合读文档。"], start=datetime(2026, 9, 9, 8, tzinfo=UTC),
        )
        separate_b = await _chat_refs(
            db, texts=["晚上更适合写代码。"], start=datetime(2026, 9, 9, 22, tzinfo=UTC),
        )
        await _topic(db, "t-two", "双来源")
        await _finding_on_topic(db, "t-two", separate_a + separate_b, statement="时段差异。")
        second = await synthesis.build_manifest(db, OWNER, "t-two")
        assert second["independent"] is True


async def test_counter_omission_and_insufficient_support_downgrade(session_factory):
    async with session_factory.begin() as db:
        await _topic(db, "t-counter", "反例主题")
        support_a = await _record_ref(db, "我喜欢上午学习。")
        support_b = await _record_ref(db, "上午效率更高。")
        counter = await _record_ref(db, "晚上学习同样高效。", role="counter")
        await _finding_on_topic(db, "t-counter", [support_a])
        await _finding_on_topic(db, "t-counter", [support_b])
        await _finding_on_topic(db, "t-counter", [counter], relation="counter")
        manifest = await synthesis.build_manifest(db, OWNER, "t-counter")
        support_ids = [synthesis._manifest_ref_key(item) for item in manifest["support"]]
        assert manifest["counter"]
        assert manifest["independent"] is True

        omitted = synthesis.validate_model_output({
            "level": "observation", "statement": "上午更高效。",
            "support_ids": support_ids, "counter_ids": [], "scope": {},
        }, manifest)
        # Ignoring an available counterexample downgrades to hypothesis and
        # always yields a follow-up question even with no limitations text.
        assert omitted["level"] == "hypothesis"
        assert "important_counter_omitted" in omitted["caveats"]
        assert omitted["questions"]
        assert any("反例" in item for item in omitted["limitations"])

        # Adopting only one support is insufficient for an observation.
        one = synthesis.validate_model_output({
            "level": "observation", "statement": "上午更高效。",
            "support_ids": support_ids[:1], "counter_ids": [], "scope": {},
            "limitations": ["记录有限"],
        }, manifest)
        assert one["level"] == "hypothesis"
        assert "insufficient_independent_evidence" in one["caveats"]


async def test_publish_revalidates_membership_and_finding_revision(session_factory):
    target = _target()
    report = _passing_report(target)
    async with session_factory.begin() as db:
        await _topic(db, "t-job", "任务主题")
        await _finding_on_topic(db, "t-job", [await _record_ref(db, "我上午学习更高效。")])
        await _finding_on_topic(db, "t-job", [await _record_ref(db, "周末晚上学习更合适。")])
        prepared = await synthesis.prepare_job(
            db, OWNER, "t-job", target=target, report=report,
            request_key=str(uuid4()),
        )
        from app.models.intelligence_job import IntelligenceJob, IntelligenceUnit

        job = await db.get(IntelligenceJob, prepared["job_id"])
        unit = await db.scalar(
            select(IntelligenceUnit).where(IntelligenceUnit.job_id == job.id)
        )
        manifest_view = job.target_snapshot["synthesis"]
        output = {
            "level": "observation", "statement": "学习时间随场景变化。",
            "support_ids": manifest_view["support_ids"],
            "counter_ids": [], "scope": {"scene": "上午/周末"},
            "limitations": ["记录覆盖有限"], "question_candidates": [],
        }
        # Reverse membership after authorisation: stale publication is rejected.
        await db.execute(
            update(TopicMembership)
            .where(TopicMembership.topic_id == "t-job")
            .values(relation="moved")
        )
        with pytest.raises(synthesis.SynthesisError):
            await synthesis.publish_from_job(db, OWNER, job, unit, output)


async def test_publish_stores_counter_omission_as_hypothesis_with_question(session_factory):
    target = _target()
    report = _passing_report(target)
    async with session_factory.begin() as db:
        await _topic(db, "t-pub", "发布主题")
        await _finding_on_topic(db, "t-pub", [await _record_ref(db, "我上午学习更高效。")])
        await _finding_on_topic(db, "t-pub", [await _record_ref(db, "周末晚上学习更合适。")])
        await _finding_on_topic(
            db, "t-pub",
            [await _record_ref(db, "深夜学习反而不专注。", role="counter")],
            relation="counter",
        )
        prepared = await synthesis.prepare_job(
            db, OWNER, "t-pub", target=target, report=report,
            request_key=str(uuid4()),
        )
        from app.models.intelligence_job import IntelligenceJob, IntelligenceUnit

        job = await db.get(IntelligenceJob, prepared["job_id"])
        unit = await db.scalar(
            select(IntelligenceUnit).where(IntelligenceUnit.job_id == job.id)
        )
        manifest_view = job.target_snapshot["synthesis"]
        result = await synthesis.publish_from_job(db, OWNER, job, unit, {
            "level": "observation", "statement": "学习时间随场景变化。",
            "support_ids": manifest_view["support_ids"], "counter_ids": [],
            "scope": {"scene": "上午/周末"},
        })
        assert result["level"] == "hypothesis"
        version = await db.get(
            PersonalFindingVersion, (result["id"], result["revision"]),
            populate_existing=True,
        )
        assert version is not None
        assert "反例" in (version.limitation or "")
        assert "待核对问题" in (version.limitation or "")


async def _seed_claim(db, text: str, *, valid_to: date | None = None) -> str:
    claim_id = str(uuid4())
    now = datetime.now(UTC)
    db.add(PersonalClaim(
        id=claim_id, user_id=OWNER, request_key=str(uuid4()),
        subject_key="custom.recall", kind="preference",
        privacy_scope="personal", allowed_purposes=["self", "planning"],
        revision=1, created_at=now,
    ))
    db.add(PersonalClaimVersion(
        claim_id=claim_id, revision=1, user_id=OWNER,
        subject_key="custom.recall", value={"text": text},
        valid_from=None, valid_to=valid_to, date_precision="day",
        known_from=now, known_to=None, recorded_at=now,
        approval_status="confirmed", provenance="manual_independent",
        source_refs=["manual:round13"], supersedes_id=None, context_excerpt=text,
    ))
    await db.flush()
    return claim_id


async def test_recall_scans_bounded_pool_pages_and_reports_scope(session_factory):
    async with session_factory.begin() as db:
        for index in range(56):
            await _seed_claim(db, f"召回测试陈述 {index:02d}")
        result = await assistant_context.recommend(
            db, OWNER, query="召回测试", purpose="self", limit=12,
        )
        scope = result["search_scope"]
        assert scope["mode"] == "local_keyword"
        assert scope["is_semantic_search"] is False
        assert scope["pages_scanned"] >= 2
        assert scope["scanned"] >= 56
        assert scope["available_total"] >= 56
        assert scope["returned"] <= scope["limit"] == 12
        assert scope["excludes_pending_review"] is True
        assert "本地" in scope["note"]
        assert len(result["candidates"]) <= 12
        # Explicit pagination marker prevents callers from assuming one page.
        from app.runtime.agent import personal_tools

        page = await personal_tools.search_personal_sources(
            db, OWNER, {"query": "", "limit": 50, "offset": 0}, None,
        )
        assert page["next_offset"] == 50


async def test_recall_dedupe_keeps_distinct_time_scopes(session_factory):
    async with session_factory.begin() as db:
        future = (datetime.now(UTC) + timedelta(days=30)).date()
        await _seed_claim(db, "相同偏好陈述。")
        await _seed_claim(db, "相同偏好陈述。", valid_to=future)
        result = await assistant_context.recommend(
            db, OWNER, query="相同偏好", purpose="self", limit=12,
        )
        same = [
            item for item in result["candidates"]
            if item["statement"] == "相同偏好陈述。"
        ]
        assert len(same) == 2
        assert sorted(str(item["valid_to"]) for item in same) != ["None", "None"]
        assert all("scope" in item for item in same)
