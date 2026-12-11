"""M2 evidence-driven interview policy over the Finding authority."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_finding import (
    FindingCitation,
    PersonalFinding,
    PersonalFindingVersion,
    PersonalTopic,
    TopicMembership,
)
from app.models.personal_interview import PersonalInterview
from app.services.intelligence import findings as kernel
from app.services.intelligence import source_refs as refs

PIPELINE = "intelligence-interview-policy-1"
STALE_DAYS = 365
_TRIGGERS = {
    "conflict": "你现在更倾向哪种说法？能不能说清各自适用的时间或场景？",
    "no_precise_source": "能不能补一条能回看的具体记录，说明这个说法来自哪件事？",
    "time_unknown": "这件事大概发生在什么时候？方便的话给一个大致时间。",
    "stale_evidence": "之前提到的这个情况，现在还适用吗？",
}


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def question_candidates(
    db: AsyncSession, owner: str, *, offset: int = 0, limit: int = 20
) -> dict:
    """Generate traceable question candidates from unresolved Finding states."""

    rows = await db.execute(
        select(PersonalFinding, PersonalFindingVersion)
        .join(
            PersonalFindingVersion,
            PersonalFindingVersion.finding_id == PersonalFinding.id,
        )
        .where(
            PersonalFinding.user_id == owner,
            PersonalFinding.status.in_(("confirmed", "needs_revalidation")),
            PersonalFindingVersion.user_id == owner,
            PersonalFindingVersion.known_to.is_(None),
            PersonalFindingVersion.rejected.is_(False),
        )
    )
    topics: dict[str, str] = {}
    for row in (await db.scalars(
        select(PersonalTopic).where(PersonalTopic.user_id == owner)
        .order_by(PersonalTopic.revision.desc())
    )).all():
        topics.setdefault(row.topic_id, row.label)
    grouped: dict[str, list[tuple[PersonalFinding, PersonalFindingVersion]]] = {}
    for finding, version in rows.all():
        grouped.setdefault(version.topic_id or version.category, []).append((finding, version))

    candidates = []
    now = datetime.now(UTC)
    stale_before = now - timedelta(days=STALE_DAYS)
    for topic_id, entries in sorted(grouped.items()):
        statements = list(dict.fromkeys(version.statement for _finding, version in entries))
        citations = (await db.scalars(
            select(FindingCitation).where(
                FindingCitation.user_id == owner,
                FindingCitation.finding_id.in_([item[0].id for item in entries]),
                FindingCitation.state == "active",
            )
        )).all()
        evidence_refs = list(dict.fromkeys(item.ref_key for item in citations))
        triggers = set()
        if len(statements) > 1:
            triggers.add("conflict")
        if not evidence_refs:
            triggers.add("no_precise_source")
        if all(
            version.date_precision == "unknown" and version.valid_from is None
            for _finding, version in entries
        ):
            triggers.add("time_unknown")
        known = [value for value in (
            _aware(version.known_from) for _finding, version in entries
        ) if value is not None]
        if known and all(value < stale_before for value in known):
            triggers.add("stale_evidence")
        for trigger in sorted(triggers):
            digest = hashlib.sha256(
                "|".join([owner, topic_id, trigger, *statements]).encode()
            ).hexdigest()
            candidates.append({
                "question_id": str(uuid5(NAMESPACE_URL, digest)),
                "question_version": 1,
                "pipeline": PIPELINE,
                "topic_id": topic_id,
                "topic_label": topics.get(topic_id, topic_id),
                "trigger": trigger,
                "prompt": _TRIGGERS[trigger],
                "finding_ids": [finding.id for finding, _version in entries],
                "claim_ids": [
                    finding.claim_id for finding, _version in entries if finding.claim_id
                ],
                "evidence_refs": evidence_refs,
                "statements": statements[:5],
            })
    window = candidates[offset:offset + limit]
    return {
        "level": "local_aggregation",
        "pipeline": PIPELINE,
        "is_semantic_synthesis": False,
        "total": len(candidates),
        "next_offset": offset + limit if offset + limit < len(candidates) else None,
        "candidates": window,
    }


async def accept_answer(
    db: AsyncSession, owner: str, interview_id: str, question_id: str
) -> dict | None:
    """Turn a saved interview answer into one exact-evidence Finding candidate."""

    row = await db.get(PersonalInterview, interview_id, populate_existing=True)
    if row is None or row.user_id != owner or row.deleted_at is not None:
        return None
    answer = (row.answers or {}).get(question_id)
    if not answer or answer.get("skipped") or not answer.get("answer"):
        return None
    text = str(answer["answer"])
    revision = int(answer.get("revision", 1))
    source_id = f"{interview_id}:{question_id}"
    ref = {
        "kind": "interview_answer", "source_id": source_id,
        "source_version": str(revision), "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support",
        "category": "self_report", "modality": "assertion",
    }
    created = await kernel.create(
        db, owner, refs=[ref], statement=text,
        category="self_report", modality="assertion", quality_state="manual",
        effect_key=f"interview-answer:{source_id}:{revision}",
        pipeline_version=PIPELINE,
    )
    version = await db.get(
        PersonalFindingVersion, (created["finding_id"], created["revision"])
    )
    question = next(
        (item for item in row.questions if item.get("id") == question_id), {}
    )
    topic_id = question.get("topic_id") or row.topic or "interview"
    if version is not None:
        version.topic_id = topic_id
        version.limitation = "访谈直接自述；只表示用户当时如此回答，当前适用性待确认。"
    membership_revision = await db.scalar(
        select(func.max(TopicMembership.revision)).where(
            TopicMembership.topic_id == topic_id,
            TopicMembership.finding_id == created["finding_id"],
            TopicMembership.relation == "support",
        )
    ) or 0
    db.add(TopicMembership(
        id=str(uuid4()), topic_id=topic_id,
        finding_id=created["finding_id"], finding_revision=created["revision"],
        relation="support", stance=None, review_state="pending",
        revision=membership_revision + 1,
    ))
    await db.flush()
    return {
        "finding_id": created["finding_id"], "revision": created["revision"],
        "topic_id": topic_id, "replayed": bool(created.get("replayed")),
    }
