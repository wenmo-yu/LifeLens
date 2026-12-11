"""M2 §7: Finding-authoritative topics, local summaries and L3 synthesis gate."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.evaluation import chat_insight_eval as evaluation
from app.models.personal_finding import (
    FindingCitation,
    PersonalFinding,
    PersonalFindingVersion,
    PersonalTopic,
    TopicMembership,
)
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.schemas.personal_interview import InterviewAnswerInput, InterviewInput
from app.services import personal_interview as interviews
from app.services.intelligence import adoption, findings, interview_policy, synthesis, topics
from app.services.intelligence import source_refs as refs

pytestmark = pytest.mark.asyncio
OWNER = "m2-topics-owner"


async def _record_ref(db, text: str) -> dict:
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
        "subject": "self", "role": "support",
    }


async def _confirmed_finding(db, text: str) -> str:
    ref = await _record_ref(db, text)
    created = await findings.create(
        db, OWNER, refs=[ref], statement=text,
        category="preference", modality="assertion",
    )
    await adoption.confirm_finding(
        db, OWNER, request_key=str(uuid4()),
        finding_id=created["finding_id"],
        expected_finding_revision=created["revision"],
        expected_statement_hash=created["statement_hash"],
        decision="confirm", approved_statement=text,
        purposes=["self"], valid_from=date(2026, 9, 8), date_precision="day",
    )
    await db.flush()
    return created["finding_id"]


async def _topic_with_members(db, finding_ids: list[str], topic_id: str, label: str):
    db.add(PersonalTopic(
        id=str(uuid4()), user_id=OWNER, topic_id=topic_id,
        label=label, aliases=[], semantic_key=None,
        revision=1, status="active", created_at=datetime.now(UTC),
    ))
    for finding_id in finding_ids:
        finding = await db.get(PersonalFinding, finding_id)
        version = await db.scalar(
            select(PersonalFindingVersion).where(
                PersonalFindingVersion.finding_id == finding_id,
                PersonalFindingVersion.revision == finding.current_revision,
            )
        )
        version.topic_id = topic_id
        db.add(TopicMembership(
            id=str(uuid4()), topic_id=topic_id, finding_id=finding_id,
            finding_revision=finding.current_revision, relation="support",
            stance=None, review_state="pending", revision=1,
        ))
    await db.flush()


def _passing_report(target: dict) -> dict:
    return {
        "target_fingerprint": evaluation.target_fingerprint(target),
        "levels": {"L3": {
            "support": 1.0, "counter_and_scope": 1.0,
            "illegal_quotes": 0, "invalid_ids": 0, "unauthorised": 0,
            "passed": True,
        }},
    }


async def test_topic_timeline_reads_findings_and_rename_preserves_facts(session_factory):
    async with session_factory() as db:
        first = await _confirmed_finding(db, "我在上午学习更高效。")
        second = await _confirmed_finding(db, "周末晚上学习更合适。")
        await _topic_with_members(db, [first, second], "t-learning", "学习时间安排")

        timeline = await topics.topic_timeline(db, OWNER, topic_id="t-learning")
        assert timeline["is_semantic_synthesis"] is False
        assert timeline["topics"][0]["entry_count"] == 2
        assert all(item["support"] for item in timeline["topics"][0]["entries"])

        before = (await db.scalars(
            select(PersonalFinding).where(PersonalFinding.user_id == OWNER)
        )).all()
        claim_ids = [item.claim_id for item in before]
        result = await topics.rename_topic(db, OWNER, "t-learning", "学习节奏", 1)
        assert result["revision"] == 2
        after = (await db.scalars(
            select(PersonalFinding).where(PersonalFinding.user_id == OWNER)
        )).all()
        assert [item.claim_id for item in after] == claim_ids
        assert next(
            item["label"] for item in await topics.list_topics(db, OWNER)
            if item["topic_id"] == "t-learning"
        ) == "学习节奏"


async def test_local_summary_and_l3_gate_create_only_evidence_bounded_findings(session_factory):
    target = {"provider": "local", "model": "m2-synthesis", "endpoint": "http://127.0.0.1:9/v1"}
    async with session_factory() as db:
        first = await _confirmed_finding(db, "我上午学习更高效。")
        second = await _confirmed_finding(db, "周末晚上学习更合适。")
        await _topic_with_members(db, [first, second], "t-synthesis", "学习时间安排")

        manifest = await synthesis.build_manifest(db, OWNER, "t-synthesis")
        assert len(manifest["support"]) == 2
        assert manifest["independent"] is True

        local = await synthesis.synthesize_local(db, OWNER, "t-synthesis")
        assert local["level"] == "observation"
        assert local["support_count"] == 2

        with pytest.raises(synthesis.SynthesisError):
            await synthesis.synthesize_model(db, OWNER, "t-synthesis", target=target)

        def generator(view: dict) -> dict:
            return {
                "level": "observation",
                "statement": "两个独立片段显示学习时间随场景不同。",
                "support_ids": view["support_ids"][:2],
                "counter_ids": [],
                "scope": {"scene": "工作日/周末"},
                "limitations": ["记录覆盖有限"],
                "question_candidates": ["现在各场景更适合什么时间？"],
            }

        semantic = await synthesis.synthesize_model(
            db, OWNER, "t-synthesis", target=target,
            report=_passing_report(target), generator=generator,
        )
        assert semantic["level"] == "observation"
        version = await db.get(
            PersonalFindingVersion, (semantic["id"], semantic["revision"])
        )
        assert version is not None
        assert version.pipeline_version == synthesis.PIPELINE
        assert version.quality_state == "validated"


async def test_synthesis_evaluation_harness_scores_contract_violations():
    target = {"provider": "local", "model": "m2-synthesis", "endpoint": "http://127.0.0.1:9/v1"}
    def generator(fixture: dict) -> dict:
        if fixture["expected_level"] == "reject":
            return {"level": "reject", "support_ids": [], "counter_ids": []}
        if fixture["expected_level"] == "hypothesis":
            return {
                "level": "hypothesis", "support_ids": fixture["support"][:1],
                "counter_ids": [], "scope": fixture.get("scope", {}),
            }
        return {
            "level": "observation", "support_ids": fixture["support"],
            "counter_ids": fixture["counter"], "scope": fixture.get("scope", {}),
            "questions": ["继续核对？"],
        }

    good = evaluation.evaluate_synthesis(generator, target)
    assert good["levels"]["L3"]["passed"] is True

    def illegal(fixture: dict) -> dict:
        return {"level": "observation", "support_ids": ["not-in-manifest"], "counter_ids": []}

    bad = evaluation.evaluate_synthesis(illegal, target)
    assert bad["levels"]["L3"]["passed"] is False
    assert bad["levels"]["L3"]["illegal_quotes"] > 0


async def test_local_topic_candidates_do_not_depend_on_identical_hash(session_factory):
    async with session_factory() as db:
        for statement, category in (
            ("我上午学习更高效", "preference"),
            ("上午学习更高效", "experience"),
        ):
            created = await findings.create(
                db, OWNER, refs=[await _record_ref(db, statement)],
                statement=statement, category=category,
            )
            version = await db.get(
                PersonalFindingVersion, (created["finding_id"], created["revision"])
            )
            version.topic_id = category
        await db.flush()
        result = await topics.similar_candidates(db, OWNER)
        assert result["is_semantic_synthesis"] is False
        assert result["candidates"]
        assert result["candidates"][0]["score"] > 0


async def test_interview_answer_becomes_exact_evidence_finding(session_factory):
    async with session_factory() as db:
        finding_id = await _confirmed_finding(db, "我倾向于晚些再安排学习。")
        # Confirmed Finding may advance to revision 2 after adoption.
        finding = await db.get(PersonalFinding, finding_id)
        version = await db.get(
            PersonalFindingVersion, (finding_id, finding.current_revision)
        )
        version.date_precision = "unknown"
        version.valid_from = None
        await db.flush()

        page = await interview_policy.question_candidates(db, OWNER)
        candidates = [item for item in page["candidates"] if finding_id in item["finding_ids"]]
        assert candidates
        assert candidates[0]["trigger"] == "time_unknown"

        created = await interviews.create_interview(db, OWNER, InterviewInput(
            request_key=uuid4(), topic=candidates[0]["topic_id"],
            questions=[candidates[0]["prompt"]],
        ))
        question_id = created.questions[0].id
        await interviews.answer_question(db, OWNER, created.id, InterviewAnswerInput(
            request_key=uuid4(), revision=created.revision,
            question_id=question_id, answer="我现在晚上 8 点可以稳定学习。",
        ))
        result = await interview_policy.accept_answer(db, OWNER, created.id, question_id)
        assert result is not None and result["finding_id"] != finding_id

        answer_finding = await db.get(PersonalFinding, result["finding_id"])
        citation = (await db.scalars(
            select(FindingCitation).where(
                FindingCitation.finding_id == answer_finding.id,
                FindingCitation.finding_revision == result["revision"],
            )
        )).first()
        assert citation is not None
        assert citation.source_kind == "interview_answer"
        assert citation.source_id == f"{created.id}:{question_id}"
