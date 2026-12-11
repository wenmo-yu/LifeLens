"""M2 L3 synthesis over an explicit Finding/topic snapshot.

No full-database prompt: only selected Findings, their exact active citations
and the permitted topic context enter the manifest. Local deterministic
grouping remains available and is always labelled as a non-semantic fallback.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.provider import ModelUnavailable, json_messages
from app.models.personal_finding import (
    FindingCitation,
    PersonalFinding,
    PersonalFindingVersion,
    PersonalTopic,
    TopicMembership,
)
from app.runtime.store import check_write_scope
from app.services import personal_decision_model as gateway
from app.services.intelligence import findings as kernel
from app.services.intelligence import source_refs as refs
from app.services.intelligence_capability import (
    CapabilityError,
    require_capability,
)

PIPELINE = "intelligence-synthesis-1"
LOCAL_PIPELINE = "intelligence-local-summary-1"
MIN_INDEPENDENT = 2


class SynthesisError(ValueError):
    pass


def _utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.isoformat()


def _ref(citation: FindingCitation) -> dict:
    return {
        "kind": citation.source_kind, "source_id": citation.source_id,
        "source_version": citation.source_version,
        "span_start": citation.span_start, "span_end": citation.span_end,
        "span_hash": citation.span_hash,
        "subject": citation.subject, "role": citation.role,
        "identity_revision": citation.identity_revision,
        "category": "reflection", "modality": "assertion",
    }


def _independent(items: list[dict]) -> bool:
    if len({(item["kind"], item["source_id"]) for item in items}) >= MIN_INDEPENDENT:
        return True
    times = sorted(value for value in (item.get("observed_at") for item in items) if value)
    return any(
        (right - left).total_seconds() >= 3600
        for left, right in zip(times, times[1:], strict=False)
    )


async def _owned_topic(db: AsyncSession, owner: str, topic_id: str) -> PersonalTopic:
    topic = await db.scalar(
        select(PersonalTopic).where(
            PersonalTopic.user_id == owner,
            (PersonalTopic.topic_id == topic_id) | (PersonalTopic.semantic_key == topic_id),
            PersonalTopic.status == "active",
        ).order_by(PersonalTopic.revision.desc()).limit(1)
    )
    if topic is None:
        raise LookupError("找不到可综合的主题")
    return topic


async def build_manifest(
    db: AsyncSession, owner: str, topic_id: str
) -> dict:
    """Build a bounded, hash-addressed snapshot from authoritative Findings."""

    topic = await _owned_topic(db, owner, topic_id)
    rows = await db.execute(
        select(PersonalFinding, PersonalFindingVersion)
        .join(
            PersonalFindingVersion,
            PersonalFindingVersion.finding_id == PersonalFinding.id,
        )
        .where(
            PersonalFinding.user_id == owner,
            PersonalFinding.status.in_(("needs_review", "confirmed")),
            PersonalFindingVersion.user_id == owner,
            PersonalFindingVersion.known_to.is_(None),
            PersonalFindingVersion.rejected.is_(False),
        )
    )
    members = {
        (finding_id, revision)
        for finding_id, revision in (await db.execute(
            select(TopicMembership.finding_id, TopicMembership.finding_revision)
            .where(TopicMembership.topic_id == topic.topic_id)
        )).all()
    }
    evidence: dict[str, dict] = {}
    selected: list[dict] = []
    for finding, version in rows.all():
        if (finding.id, version.revision) not in members and version.topic_id != topic.topic_id:
            continue
        citations = (await db.scalars(
            select(FindingCitation).where(
                FindingCitation.user_id == owner,
                FindingCitation.finding_id == finding.id,
                FindingCitation.finding_revision == version.revision,
                FindingCitation.state == "active",
            )
        )).all()
        citation_refs = [_ref(item) for item in citations]
        for item in citation_refs:
            item["finding_id"] = finding.id
            item["finding_revision"] = version.revision
            evidence[_manifest_ref_key(item)] = item
        selected.append({
            "finding_id": finding.id, "revision": version.revision,
            "statement": version.statement, "status": finding.status,
            "topic_id": topic.topic_id,
            "observed_from": _utc(version.observed_from),
            "observed_to": _utc(version.observed_to),
            "scope": version.scene_scope,
            "limitation": version.limitation,
        })
    if not selected:
        raise SynthesisError("该主题没有可综合的 Finding")
    support = [item for item in evidence.values() if item["role"] == "support"]
    counter = [item for item in evidence.values() if item["role"] == "counter"]
    payload = {
        "topic_id": topic.topic_id, "topic_label": topic.label,
        "findings": selected,
        "support": [_manifest_ref_key(item) for item in support],
        "counter": [_manifest_ref_key(item) for item in counter],
        "pipeline": PIPELINE,
    }
    manifest_hash = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    return {
        "topic_id": topic.topic_id, "topic_label": topic.label,
        "manifest_hash": manifest_hash, "findings": selected,
        "support": support, "counter": counter,
        "independent": _independent([
            {**item, "observed_at": _parse_time(item.get("observed_at"))}
            for item in support
        ]),
        "pipeline": PIPELINE,
    }


def _manifest_ref_key(ref: dict) -> str:
    return "|".join(str(ref.get(key) or "") for key in (
        "kind", "source_id", "source_version", "span_start", "span_end",
        "span_hash", "role", "identity_revision",
    ))


def _parse_time(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return datetime.fromisoformat(str(value))


async def _store_observation(
    db: AsyncSession, owner: str, manifest: dict, statement: str, *,
    level: str, limitation: str, questions: list[str], pipeline: str,
    effect_key: str,
) -> dict:
    selected_refs = manifest["support"] + manifest["counter"]
    if not selected_refs:
        raise SynthesisError("综合观察没有合法精确证据")
    created = await kernel.create(
        db, owner, refs=selected_refs, statement=statement,
        category="hypothesis" if level == "hypothesis" else "reflection",
        modality="assertion" if level != "hypothesis" else "hypothesis",
        quality_state="experimental" if pipeline == LOCAL_PIPELINE else "validated",
        effect_key=effect_key, pipeline_version=pipeline,
    )
    version = await db.get(
        PersonalFindingVersion, (created["finding_id"], created["revision"])
    )
    if version is not None:
        version.topic_id = manifest["topic_id"]
        version.limitation = limitation
    seen_memberships: set[tuple[str, str]] = set()
    for item in manifest["support"] + manifest["counter"]:
        role = item["role"]
        if role in seen_memberships:
            continue
        seen_memberships.add(role)
        db.add(TopicMembership(
            id=str(uuid4()), topic_id=manifest["topic_id"],
            finding_id=created["finding_id"], finding_revision=created["revision"],
            relation=role, stance=None, review_state="pending", revision=1,
        ))
    await db.flush()
    return {
        "status": "created" if not created.get("replayed") else "reused",
        "id": created["finding_id"],
        "revision": created["revision"],
        "level": level,
        "topic_id": manifest["topic_id"],
        "independent": manifest["independent"],
        "support_count": len(manifest["support"]),
        "counter_count": len(manifest["counter"]),
        "question_candidates": questions,
    }


async def synthesize_local(
    db: AsyncSession, owner: str, topic_id: str
) -> dict:
    """Deterministic L0/L1 grouping, explicitly never a semantic synthesis."""

    await check_write_scope(db, owner)
    manifest = await build_manifest(db, owner, topic_id)
    if len(manifest["support"]) < MIN_INDEPENDENT or not manifest["independent"]:
        raise SynthesisError("至少需要两条独立来源片段才能本地汇总")
    quoted = []
    for item in manifest["support"][:3]:
        resolved = await refs.resolve(db, owner, item)
        text = resolved["text"][resolved["span_start"]:resolved["span_end"]]
        quoted.append(text)
    statement = "在多段独立本人原文中：" + "；".join(quoted)
    limitation = "本地确定性汇总，不是语义综合；不代表稳定人格，当前适用性待确认。"
    digest = hashlib.sha256(
        ("|".join(quoted) + statement).encode()
    ).hexdigest()[:16]
    return await _store_observation(
        db, owner, manifest, statement[:700], level="observation",
        limitation=limitation, questions=[], pipeline=LOCAL_PIPELINE,
        effect_key=f"synthesis-local:{manifest['manifest_hash']}:{digest}",
    )


def validate_model_output(output: dict, manifest: dict) -> dict:
    """Reject any observation whose evidence is outside the frozen manifest."""

    allowed_support = {_manifest_ref_key(item) for item in manifest["support"]}
    allowed_counter = {_manifest_ref_key(item) for item in manifest["counter"]}
    support = list(dict.fromkeys(output.get("support_ids") or []))
    counter = list(dict.fromkeys(output.get("counter_ids") or []))
    if not set(support) <= allowed_support or not set(counter) <= allowed_counter:
        raise SynthesisError("综合引用了快照外或角色错误的证据")
    if not support:
        raise SynthesisError("综合观察缺少支持证据")
    level = output.get("level", "hypothesis")
    if level not in ("observation", "hypothesis"):
        raise SynthesisError("未知的综合等级")
    if level == "observation" and (len(support) < MIN_INDEPENDENT or not manifest["independent"]):
        level = "hypothesis"
    statement = str(output.get("statement") or "").strip()
    if not statement or len(statement) > 1200:
        raise SynthesisError("综合陈述无效")
    scope = output.get("scope") if isinstance(output.get("scope"), dict) else {}
    questions = [str(item) for item in (output.get("question_candidates") or [])][:5]
    return {
        "statement": statement, "level": level,
        "support_ids": support, "counter_ids": counter,
        "scope": scope, "questions": questions,
        "limitations": [str(item) for item in (output.get("limitations") or [])][:5],
    }


async def synthesize_model(
    db: AsyncSession, owner: str, topic_id: str, *, target: dict,
    report: dict | None = None,
    generator: Callable[[dict], dict] | None = None,
) -> dict:
    """L3 path: gate first, then call only with the bounded topic manifest."""

    await check_write_scope(db, owner)
    try:
        require_capability(target, "L3", report=report)
    except CapabilityError as exc:
        raise SynthesisError(str(exc)) from exc
    manifest = await build_manifest(db, owner, topic_id)
    schema = {
        "type": "object",
        "properties": {
            "statement": {"type": "string"}, "level": {"enum": ["observation", "hypothesis"]},
            "support_ids": {"type": "array", "items": {"type": "string"}},
            "counter_ids": {"type": "array", "items": {"type": "string"}},
            "scope": {"type": "object"}, "limitations": {"type": "array"},
            "question_candidates": {"type": "array"},
        },
        "required": ["statement", "support_ids", "counter_ids"],
    }
    manifest_view = {
        "topic_id": manifest["topic_id"], "topic_label": manifest["topic_label"],
        "findings": manifest["findings"],
        "support_ids": [_manifest_ref_key(item) for item in manifest["support"]],
        "counter_ids": [_manifest_ref_key(item) for item in manifest["counter"]],
        "independent": manifest["independent"],
    }
    if generator is None:
        from app.schemas.personal_planning import DecisionModelTarget

        target_obj = target if hasattr(target, "provider") else DecisionModelTarget(**target)
        provider = gateway._provider(target_obj)
        messages = json_messages(
            "只允许使用给定精确证据；不得推断稳定人格、因果或标签。",
            json.dumps(manifest_view, ensure_ascii=False), schema,
        )
        try:
            output, _usage = await provider.generate_json_with_usage(
                messages=messages, operation="personal.synthesis",
            )
        except ModelUnavailable as exc:
            raise SynthesisError("模型没有返回可核对的语义综合") from exc
    else:
        output = generator(manifest_view)
    validated = validate_model_output(output, manifest)
    limitations = "; ".join(validated["limitations"]) or (
        "基于所选快照；记录覆盖有限，当前适用性待用户确认。"
    )
    digest = hashlib.sha256(
        (validated["statement"] + manifest["manifest_hash"]).encode()
    ).hexdigest()[:16]
    return await _store_observation(
        db, owner, manifest, validated["statement"], level=validated["level"],
        limitation=limitations, questions=validated["questions"],
        pipeline=PIPELINE,
        effect_key=f"synthesis-l3:{manifest['manifest_hash']}:{digest}",
    )


async def synthesize_page(db: AsyncSession, owner: str, offset: int, limit: int) -> dict:
    """List local/model observations created by this service."""

    query = select(PersonalFinding).where(
        PersonalFinding.user_id == owner,
        PersonalFinding.status != "withdrawn",
    )
    rows = (await db.scalars(
        query.order_by(PersonalFinding.updated_at.desc(), PersonalFinding.id)
        .offset(offset).limit(limit)
    )).all()
    items = []
    for row in rows:
        version = await db.scalar(
            select(PersonalFindingVersion).where(
                PersonalFindingVersion.finding_id == row.id,
                PersonalFindingVersion.revision == row.current_revision,
            )
        )
        if version is None or version.pipeline_version not in (PIPELINE, LOCAL_PIPELINE):
            continue
        items.append({
            "id": row.id, "statement": version.statement, "status": row.status,
            "level": "observation", "topic_id": version.topic_id,
            "is_semantic_synthesis": version.pipeline_version == PIPELINE,
        })
    return {
        "total": len(items),
        "next_offset": offset + limit if len(items) == limit else None,
        "items": items,
    }
