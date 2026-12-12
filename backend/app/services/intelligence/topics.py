"""M2 Finding-authoritative topic views and versioned user topic operations.

The timeline is an evidence-bounded local view, never a semantic synthesis.
Topic merge/split/rename changes only membership and labels; Findings, Claims,
evidence spans and time ranges are never rewritten.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_finding import (
    FindingCitation,
    PersonalFinding,
    PersonalFindingVersion,
    PersonalTopic,
    TopicMembership,
)
from app.runtime.store import check_write_scope

PIPELINE = "intelligence-topic-timeline-1"
ACTIVE_STATUSES = ("needs_review", "needs_revalidation", "confirmed")
# C2: TopicMembership is the sole organisation authority. Only these relations
# place a finding in a topic; `moved` is the historical trace of a merge/split.
ACTIVE_MEMBER_RELATIONS = ("support", "counter", "context")


async def active_memberships(
    db: AsyncSession, owner: str, topic_id: str | None = None,
) -> dict[str, str]:
    """Current finding_id -> topic_id from active memberships (C2).

    Topic placement belongs to a finding across revisions: a review/version
    change does not move it. The newest active membership wins, so a merge/split
    snapshot replaces prior placement in one view without losing current rows.
    """
    query = (
        select(TopicMembership)
        .join(PersonalFinding, PersonalFinding.id == TopicMembership.finding_id)
        .where(
            PersonalFinding.user_id == owner,
            TopicMembership.relation.in_(ACTIVE_MEMBER_RELATIONS),
        )
        .order_by(TopicMembership.revision.desc(), TopicMembership.finding_revision.desc())
    )
    if topic_id is not None:
        query = query.where(TopicMembership.topic_id == topic_id)
    result: dict[str, str] = {}
    for row in (await db.scalars(query)).all():
        result.setdefault(row.finding_id, row.topic_id)
    return result


def _utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.isoformat()


def _key(version: PersonalFindingVersion, topic: PersonalTopic | None) -> str:
    return topic.topic_id if topic is not None else (version.topic_id or version.category)


async def _topics_by_id(db: AsyncSession, owner: str) -> dict[str, PersonalTopic]:
    rows = await db.scalars(
        select(PersonalTopic).where(PersonalTopic.user_id == owner)
        .order_by(PersonalTopic.topic_id, PersonalTopic.revision.desc())
    )
    result: dict[str, PersonalTopic] = {}
    for row in rows.all():
        result.setdefault(row.topic_id, row)
    return result


async def topic_timeline(
    db: AsyncSession, owner: str, *, topic_id: str | None = None,
    offset: int = 0, limit: int = 20,
) -> dict:
    """Group current and historical Finding versions by stable topic id."""

    topics = await _topics_by_id(db, owner)
    membership = await active_memberships(db, owner)
    rows = await db.execute(
        select(PersonalFinding, PersonalFindingVersion)
        .join(
            PersonalFindingVersion,
            PersonalFindingVersion.finding_id == PersonalFinding.id,
        )
        .where(
            PersonalFinding.user_id == owner,
            PersonalFindingVersion.user_id == owner,
            PersonalFinding.status.in_(ACTIVE_STATUSES),
            PersonalFindingVersion.rejected.is_(False),
        )
        .order_by(
            PersonalFindingVersion.known_from,
            PersonalFinding.id,
            PersonalFindingVersion.revision,
        )
    )
    grouped: dict[str, list[dict]] = defaultdict(list)
    historical: dict[str, list[str]] = defaultdict(list)
    for finding, version in rows.all():
        if version.known_to is not None:
            historical[finding.id].append(version.statement)
            continue
        # C2: organisation is owned by active TopicMembership, not the legacy
        # version.topic_id/category. Ungrouped findings are explicit, not a
        # fabricated category topic.
        key = membership.get(finding.id) or "ungrouped"
        topic = topics.get(key)
        citations = (await db.scalars(
            select(FindingCitation).where(
                FindingCitation.user_id == owner,
                FindingCitation.finding_id == finding.id,
                FindingCitation.finding_revision == version.revision,
                FindingCitation.state == "active",
            )
        )).all()
        def evidence_label(item: FindingCitation) -> str:
            return item.origin_hint or (
                f"{item.source_kind}:{item.source_id}:{item.source_version}"
            )

        support = [evidence_label(item) for item in citations if item.role == "support"]
        counter_evidence = [
            evidence_label(item) for item in citations if item.role == "counter"
        ]
        grouped[key].append({
            "finding_id": finding.id,
            "claim_id": finding.claim_id,
            "revision": version.revision,
            "statement": version.statement,
            "status": finding.status,
            "historical": version.known_to is not None,
            "occurred_at": _utc(version.observed_from) or _utc(version.known_from),
            "known_at": _utc(version.known_from),
            "support": support,
            "counter_evidence": counter_evidence,
            "scope": {
                "valid_from": version.valid_from.isoformat() if version.valid_from else None,
                "valid_to": version.valid_to.isoformat() if version.valid_to else None,
                "scene": version.scene_scope,
                "date_precision": version.date_precision,
            },
        })

    result: list[dict] = []
    for key in sorted(grouped):
        entries = grouped[key]
        for index, entry in enumerate(entries):
            counter_statements = [
                statement for statement in dict.fromkeys(historical.get(entry["finding_id"], []))
                if statement != entry["statement"]
            ]
            for earlier in entries[:index]:
                if earlier["statement"] != entry["statement"]:
                    counter_statements.append(earlier["statement"])
            entry["counter"] = [
                {
                    "claim_id": entry["claim_id"] or entry["finding_id"],
                    "revision": entry["revision"] - 1,
                    "statement": statement,
                }
                for statement in dict.fromkeys(counter_statements)
            ]
            entry["state"] = (
                "historical" if entry["historical"] else
                "confirmed" if entry["status"] == "confirmed" else "needs_review"
            )
            unknowns = []
            if not entry["support"] and not entry["counter_evidence"]:
                unknowns.append("no_precise_source")
            if entry["scope"]["date_precision"] == "unknown" and not entry["scope"]["valid_from"]:
                unknowns.append("time_unknown")
            if entry["historical"]:
                unknowns.append("superseded_by_newer_statement")
            else:
                unknowns.append("current_applicability_unknown")
            entry["unknowns"] = unknowns
        topic = topics.get(key)
        result.append({
            "topic_key": key,
            "label": topic.label if topic else key,
            "entry_count": len(entries),
            "entries": entries,
        })

    if topic_id is not None:
        result = [item for item in result if item["topic_key"] == topic_id]
    window = result[offset:offset + limit]
    return {
        "level": "local_aggregation",
        "pipeline": PIPELINE,
        "is_semantic_synthesis": False,
        "note": "基于 Finding 精确证据的本地聚合，不是语义综合结论。",
        "total_topics": len(result),
        "next_offset": offset + limit if offset + limit < len(result) else None,
        "topics": window,
    }


def _terms(text: str) -> set[str]:
    """Local n-gram retrieval: no remote embedding and no semantic claim."""

    normalized = re.sub(r"[\s，。！？、；：,.!?;:]+", "", text.lower())
    if len(normalized) < 2:
        return {normalized} if normalized else set()
    return {
        normalized[index:index + 2] for index in range(len(normalized) - 1)
    }


async def similar_candidates(
    db: AsyncSession, owner: str, *, limit: int = 10, threshold: float = 0.3
) -> dict:
    """Find locally similar Findings across topics for user-reviewed merging."""

    rows = (await db.execute(
        select(PersonalFinding, PersonalFindingVersion)
        .join(
            PersonalFindingVersion,
            PersonalFindingVersion.finding_id == PersonalFinding.id,
        )
        .where(
            PersonalFinding.user_id == owner,
            PersonalFinding.status.in_(ACTIVE_STATUSES),
            PersonalFindingVersion.user_id == owner,
            PersonalFindingVersion.known_to.is_(None),
            PersonalFindingVersion.rejected.is_(False),
        )
    )).all()
    entries = []
    for finding, version in rows:
        key = version.topic_id or version.category
        terms = _terms(version.statement)
        if terms:
            entries.append((finding.id, version.revision, key, version.statement, terms))
    candidates = []
    for index, left in enumerate(entries):
        for right in entries[index + 1:]:
            if left[0] == right[0] or left[2] == right[2]:
                continue
            union = left[4] | right[4]
            score = len(left[4] & right[4]) / len(union) if union else 0
            if score >= threshold:
                candidates.append({
                    "left_finding_id": left[0], "left_revision": left[1],
                    "left_topic": left[2], "left_statement": left[3],
                    "right_finding_id": right[0], "right_revision": right[1],
                    "right_topic": right[2], "right_statement": right[3],
                    "score": round(score, 3),
                })
    candidates.sort(key=lambda item: item["score"], reverse=True)
    return {
        "level": "local_aggregation", "pipeline": PIPELINE,
        "is_semantic_synthesis": False,
        "total": len(candidates), "candidates": candidates[:limit],
    }


async def list_topics(db: AsyncSession, owner: str) -> list[dict]:
    topics = await _topics_by_id(db, owner)
    result = {
        topic.topic_id: {
            "topic_id": topic.topic_id, "label": topic.label,
            "revision": topic.revision, "status": topic.status,
            "aliases": topic.aliases or [], "semantic_key": topic.semantic_key,
        }
        for topic in topics.values()
    }
    # C2: no implicit category topics. A category is not a topic authority;
    # only explicit PersonalTopic rows (incl. those referenced by active
    # memberships) appear. Findings with no active membership are ungrouped,
    # which is a state, not a topic.
    for topic_id in set((await active_memberships(db, owner)).values()):
        if topic_id in topics or topic_id == "ungrouped":
            continue
        result.setdefault(topic_id, {
            "topic_id": topic_id, "label": topic_id,
            "revision": 1, "status": "active", "aliases": [], "semantic_key": None,
        })
    return sorted(result.values(), key=lambda item: item["label"])


async def _owned_topic(
    db: AsyncSession, owner: str, topic_id: str, expected_revision: int | None = None
) -> PersonalTopic:
    query = select(PersonalTopic).where(
        PersonalTopic.user_id == owner, PersonalTopic.topic_id == topic_id,
    )
    if expected_revision is not None:
        query = query.where(PersonalTopic.revision == expected_revision)
    topic = await db.scalar(query.order_by(PersonalTopic.revision.desc()).limit(1))
    if topic is None:
        raise LookupError("找不到主题或版本不匹配")
    return topic


async def _next_revision(db: AsyncSession, owner: str, topic_id: str) -> int:
    value = await db.scalar(
        select(func.max(PersonalTopic.revision)).where(
            PersonalTopic.user_id == owner, PersonalTopic.topic_id == topic_id
        )
    )
    return int(value or 0) + 1


async def _retire(db: AsyncSession, topic: PersonalTopic) -> None:
    await db.execute(
        update(PersonalTopic)
        .where(PersonalTopic.id == topic.id)
        .values(status="superseded")
    )


async def rename_topic(
    db: AsyncSession, owner: str, topic_id: str, label: str, expected_revision: int
) -> dict:
    """Rename a topic without touching findings, claims or evidence."""

    await check_write_scope(db, owner)
    if not label.strip():
        raise ValueError("主题名称不能为空")
    current = await _owned_topic(db, owner, topic_id, expected_revision)
    revision = await _next_revision(db, owner, topic_id)
    replacement = PersonalTopic(
        id=str(uuid4()), user_id=owner, topic_id=topic_id,
        label=label.strip(), aliases=list(current.aliases or []),
        semantic_key=current.semantic_key, revision=revision,
        status="active", created_at=datetime.now(UTC),
    )
    db.add(replacement)
    await _retire(db, current)
    await db.flush()
    return {"topic_id": topic_id, "label": replacement.label, "revision": revision}


async def merge_topics(
    db: AsyncSession, owner: str, source_topic_id: str, target_topic_id: str,
    *, expected_source_revision: int, expected_target_revision: int,
) -> dict:
    """Move membership to a target topic; never merge Claim bodies or facts."""

    await check_write_scope(db, owner)
    if source_topic_id == target_topic_id:
        raise ValueError("不能把主题合并到自身")
    source = await _owned_topic(db, owner, source_topic_id, expected_source_revision)
    target = await _owned_topic(db, owner, target_topic_id, expected_target_revision)
    memberships = (await db.scalars(
        select(TopicMembership).where(TopicMembership.topic_id == source.topic_id)
    )).all()
    max_revision = await db.scalar(
        select(func.max(TopicMembership.revision)).where(
            TopicMembership.topic_id == target.topic_id
        )
    ) or 0
    for index, membership in enumerate(memberships, start=1):
        # C2: retire the old placement in the same transaction; a moved member
        # must not still appear under the source topic in any consumer.
        prior_relation = membership.relation
        if prior_relation in ACTIVE_MEMBER_RELATIONS:
            membership.relation = "moved"
        db.add(TopicMembership(
            id=str(uuid4()), topic_id=target.topic_id,
            finding_id=membership.finding_id, finding_revision=membership.finding_revision,
            relation=prior_relation if prior_relation in ACTIVE_MEMBER_RELATIONS else "support",
            stance=membership.stance,
            review_state="pending", revision=max_revision + index,
        ))
    replacement = PersonalTopic(
        id=str(uuid4()), user_id=owner, topic_id=target.topic_id,
        label=target.label, aliases=list(dict.fromkeys(
            [*target.aliases, source.label, *list(source.aliases or [])]
        )), semantic_key=target.semantic_key,
        revision=await _next_revision(db, owner, target.topic_id),
        status="active", created_at=datetime.now(UTC),
    )
    db.add(replacement)
    await _retire(db, source)
    await _retire(db, target)
    await db.flush()
    return {
        "source_topic_id": source.topic_id, "topic_id": target.topic_id,
        "moved": len(memberships), "revision": replacement.revision,
    }


async def split_topic(
    db: AsyncSession, owner: str, source_topic_id: str, finding_ids: list[str],
    label: str, *, expected_revision: int,
) -> dict:
    """Move selected members into a new topic; history stays traceable."""

    await check_write_scope(db, owner)
    if not finding_ids or not label.strip():
        raise ValueError("拆分需要目标 Findings 和新主题名称")
    source = await _owned_topic(db, owner, source_topic_id, expected_revision)
    memberships = (await db.scalars(
        select(TopicMembership).where(
            TopicMembership.topic_id == source.topic_id,
            TopicMembership.finding_id.in_(finding_ids),
        )
    )).all()
    if not memberships:
        raise LookupError("所选 Finding 不属于该主题")
    new_topic_id = str(uuid4())
    db.add(PersonalTopic(
        id=str(uuid4()), user_id=owner, topic_id=new_topic_id,
        label=label.strip(), aliases=[], semantic_key=None,
        revision=1, status="active", created_at=datetime.now(UTC),
    ))
    for membership in memberships:
        prior_relation = membership.relation
        if prior_relation in ACTIVE_MEMBER_RELATIONS:
            membership.relation = "moved"
        db.add(TopicMembership(
            id=str(uuid4()), topic_id=new_topic_id,
            finding_id=membership.finding_id, finding_revision=membership.finding_revision,
            relation=prior_relation if prior_relation in ACTIVE_MEMBER_RELATIONS else "support",
            stance=membership.stance,
            review_state="pending", revision=1,
        ))
    source_revision = await _next_revision(db, owner, source.topic_id)
    db.add(PersonalTopic(
        id=str(uuid4()), user_id=owner, topic_id=source.topic_id,
        label=source.label, aliases=list(source.aliases or []),
        semantic_key=source.semantic_key, revision=source_revision,
        status="active", created_at=datetime.now(UTC),
    ))
    await _retire(db, source)
    await db.flush()
    return {
        "source_topic_id": source.topic_id, "topic_id": new_topic_id,
        "moved": len(memberships), "revision": 1,
    }
