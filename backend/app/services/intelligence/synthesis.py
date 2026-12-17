"""M2 L3 synthesis over an explicit Finding/topic snapshot.

No full-database prompt: only selected Findings, their exact active citations
and the permitted topic context enter the manifest. Local deterministic
grouping remains available and is always labelled as a non-semantic fallback.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select, update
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

# B1: the L3 operation handler shares the extraction worker's authorisation,
# lease, budget and receipt protocol; only prompt/schema/validation differ.
SYSTEM_PROMPT = (
    "只允许使用给定精确证据；不得推断稳定人格、因果或标签。每个支持或反例"
    "必须给出给定的精确 ID。未找到充分依据时说明不足，不强行得出结论。"
)
SCHEMA = {
    "type": "object",
    "properties": {
        "statement": {"type": "string"},
        "level": {"enum": ["observation", "hypothesis"]},
        "support_ids": {"type": "array", "items": {"type": "string"}},
        "counter_ids": {"type": "array", "items": {"type": "string"}},
        "scope": {"type": "object"},
        "limitations": {"type": "array"},
        "question_candidates": {"type": "array"},
    },
    "required": ["statement", "support_ids", "counter_ids"],
}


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
        "observed_at": _utc(citation.observed_at),
        "origin_hint": citation.origin_hint,
        "origin_group": None,
        "scene_scope": None,
        "category": "reflection", "modality": "assertion",
    }


def _independent(items: list[dict]) -> bool:
    """Conservative independence by real ORIGIN FAMILY and situation (K24).

    Distinct message ids or timestamps are not enough: many messages from one
    logical conversation, one imported identity, one interview or one review
    feedback are a single origin family. Independence needs at least two
    distinct families, distinct exact spans, and not one shared named scene.
    When actual event times are available, two items within the same hour are
    one situation; without event time the two-family signal is used but the
    caller keeps the limitation for review.
    """
    families = {
        str(item.get("origin_group") or f"{item['kind']}:{item['source_id']}")
        for item in items
    }
    if len(families) < MIN_INDEPENDENT:
        return False
    spans = {
        (
            item.get("kind"), item.get("source_id"), item.get("source_version"),
            item.get("span_start"), item.get("span_end"), item.get("span_hash"),
        )
        for item in items
    }
    if len(spans) < MIN_INDEPENDENT:
        return False
    scenes = [str(item.get("scene_scope") or "").strip() for item in items]
    named = [scene for scene in scenes if scene]
    if len(named) >= MIN_INDEPENDENT and len(set(named)) == 1:
        return False
    parsed = [_parse_time(value) if value else None for value in (
        item.get("observed_at") for item in items
    )]
    times = sorted(value for value in parsed if value is not None)
    if len(times) >= MIN_INDEPENDENT:
        return any(
            (right - left).total_seconds() >= 3600
            for left, right in zip(times, times[1:], strict=False)
        )
    # No event-time metadata: two distinct origin families remain a weak but
    # usable signal; the finding keeps its limitation for review.
    return True


def _adopted_independent(keys: list[str], ref_by_key: dict[str, dict]) -> bool:
    items = []
    for key in keys:
        item = ref_by_key.get(key)
        if item is None:
            continue
        items.append({**item, "observed_at": _parse_time(item.get("observed_at"))})
    return _independent(items)


# C3/K24: an output that ignores counter-evidence or lacks independent support
# is downgraded to a hypothesis and must carry a follow-up question.
_COUNTER_OMITTED_LIMIT = "快照中包含反例或不同场景证据，本次结论未纳入这些证据。"
_INSUFFICIENT_LIMIT = "证据不足或来源不独立，本次仅作为待核对假设。"
_COUNTER_QUESTION = "快照中的反例或不同场景证据是否适用？在什么条件下结论成立？"
_COUNTER_ACK_PREFIX = "已核对反例："


def _counter_acknowledged(omitted: list[str], limitations: list[str]) -> bool:
    """Only an explicit, id-bearing acknowledgement can explain omitted counters."""
    if not omitted:
        return True
    return any(
        str(text).startswith(_COUNTER_ACK_PREFIX)
        and all(identifier in str(text) for identifier in omitted)
        for text in limitations
    )
_INSUFFICIENT_QUESTION = "还需要哪些具体的独立经历或场景来核对这一假设？"


def _apply_evidence_caveats(
    *,
    level: str,
    adopted_independent: bool,
    support_count: int,
    counter_ids: list[str],
    adopted_counter: list[str],
    limitations: list[str],
    questions: list[str],
) -> tuple[str, list[str], list[str], list[str]]:
    """Downgrade unsupported observations and add explicit follow-up (K24)."""
    caveats: list[str] = []
    insufficient = support_count < MIN_INDEPENDENT or not adopted_independent
    if level == "observation" and insufficient:
        level = "hypothesis"
        caveats.append("insufficient_independent_evidence")
        if _INSUFFICIENT_LIMIT not in limitations:
            limitations.append(_INSUFFICIENT_LIMIT)
        if _INSUFFICIENT_QUESTION not in questions:
            questions.append(_INSUFFICIENT_QUESTION)
    omitted = [identifier for identifier in counter_ids if identifier not in adopted_counter]
    acknowledged = _counter_acknowledged(omitted, limitations)
    if omitted and not acknowledged:
        level = "hypothesis"
        caveats.append("important_counter_omitted")
        limitations.append(_COUNTER_OMITTED_LIMIT)
        questions.append(_COUNTER_QUESTION)
    return level, limitations, questions, caveats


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
            # C3: a derived observation/hypothesis is never independent original
            # evidence for a later synthesis; only source-backed findings are.
            PersonalFindingVersion.pipeline_version.notin_((PIPELINE, LOCAL_PIPELINE)),
        )
    )
    # C2: one active-membership authority shared with timeline/interview.
    from app.services.intelligence import topics as topic_service

    members = {
        finding_id
        for finding_id, placed_topic in (await topic_service.active_memberships(db, owner)).items()
        if placed_topic == topic.topic_id
    }
    evidence: dict[str, dict] = {}
    selected: list[dict] = []
    for finding, version in rows.all():
        if finding.id not in members:
            continue
        citations = (await db.scalars(
            select(FindingCitation).where(
                FindingCitation.user_id == owner,
                FindingCitation.finding_id == finding.id,
                FindingCitation.finding_revision == version.revision,
                FindingCitation.state == "active",
            )
        )).all()
        for citation in citations:
            item = _ref(citation)
            # K24: resolve the real source for the server-derived origin family
            # and event time; never trust a client hint or a message-id count.
            try:
                resolved = await refs.resolve(db, owner, item, require_current=True)
            except (refs.RefError, ValueError, KeyError, TypeError):
                # A citation whose exact source is no longer readable cannot
                # support a new synthesis; it is omitted instead of guessed.
                continue
            item["origin_group"] = (
                resolved.get("origin_group") or f"{item['kind']}:{item['source_id']}"
            )
            item["origin_hint"] = resolved.get("origin_hint") or item["origin_hint"]
            item["observed_at"] = _utc(resolved.get("observed_at")) or item["observed_at"]
            item["scene_scope"] = version.scene_scope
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
        "topic_revision": topic.revision,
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
    effect_key: str, scope: dict | None = None,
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
        # Keep follow-up questions visible on the stored version so a
        # downgraded hypothesis is actionable after the job finishes.
        stored_limitation = limitation
        if questions:
            stored_limitation = (
                f"{limitation}；待核对问题：" + "；".join(questions)
            )[:2000]
        version.limitation = stored_limitation
        if scope:
            # Preserve the model's structured applicability instead of dropping
            # it; a compact JSON string keeps the existing column contract.
            version.scene_scope = json.dumps(scope, ensure_ascii=False)[:2000]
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
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner)
    except migration_service.OwnerMigrationRequired as exc:
        raise SynthesisError(str(exc)) from exc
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
    statement = str(output.get("statement") or "").strip()
    if not statement or len(statement) > 1200:
        raise SynthesisError("综合陈述无效")
    scope = output.get("scope") if isinstance(output.get("scope"), dict) else {}
    questions = [str(item) for item in (output.get("question_candidates") or [])][:5]
    limitations = [str(item) for item in (output.get("limitations") or [])][:5]
    ref_by_key = {_manifest_ref_key(item): item for item in (
        manifest["support"] + manifest["counter"]
    )}
    level, limitations, questions, caveats = _apply_evidence_caveats(
        level=level,
        adopted_independent=_adopted_independent(support, ref_by_key),
        support_count=len(support),
        counter_ids=list(allowed_counter),
        adopted_counter=counter,
        limitations=limitations,
        questions=questions,
    )
    return {
        "statement": statement, "level": level,
        "support_ids": support, "counter_ids": counter,
        "scope": scope, "questions": questions,
        "limitations": limitations, "caveats": caveats,
    }


async def synthesize_model(
    db: AsyncSession, owner: str, topic_id: str, *, target: dict,
    report: dict | None = None,
    generator: Callable[[dict], dict] | None = None,
) -> dict:
    """L3 path: gate first, then call only with the bounded topic manifest."""

    await check_write_scope(db, owner)
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner)
    except migration_service.OwnerMigrationRequired as exc:
        raise SynthesisError(str(exc)) from exc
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
        "topic_revision": manifest.get("topic_revision"),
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
    # C3: store ONLY the model-adopted subset, recompute independence on it.
    # Map model IDs back to the exact frozen ref dicts (no lossy string parsing).
    ref_by_key = {_manifest_ref_key(item): item for item in (
        manifest["support"] + manifest["counter"]
    )}
    adopted = {
        "topic_id": manifest["topic_id"],
        "support": [ref_by_key[key] for key in validated["support_ids"] if key in ref_by_key],
        "counter": [ref_by_key[key] for key in validated["counter_ids"] if key in ref_by_key],
    }
    adopted["independent"] = _independent([
        {**item, "observed_at": _parse_time(item.get("observed_at"))}
        for item in adopted["support"]
    ])
    level = validated["level"]
    if level == "observation" and (
        len(adopted["support"]) < MIN_INDEPENDENT or not adopted["independent"]
    ):
        level = "hypothesis"
    digest = hashlib.sha256(
        (validated["statement"] + manifest["manifest_hash"]).encode()
    ).hexdigest()[:16]
    return await _store_observation(
        db, owner, adopted, validated["statement"], level=level,
        limitation=limitations, questions=validated["questions"],
        pipeline=PIPELINE,
        effect_key=f"synthesis-l3:{manifest['manifest_hash']}:{digest}",
    )


async def synthesize_page(db: AsyncSession, owner: str, offset: int, limit: int) -> dict:
    """List local/model observations created by this service."""

    current_versions = select(PersonalFindingVersion.finding_id).where(
        PersonalFindingVersion.user_id == owner,
        PersonalFindingVersion.known_to.is_(None),
        PersonalFindingVersion.pipeline_version.in_((PIPELINE, LOCAL_PIPELINE)),
    )
    query = select(PersonalFinding).where(
        PersonalFinding.user_id == owner,
        PersonalFinding.status != "withdrawn",
        PersonalFinding.id.in_(current_versions),
    )
    total = int(await db.scalar(
        select(func.count()).select_from(query.subquery())
    ) or 0)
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
        if version is None:
            continue
        level = (
            "hypothesis"
            if version.category == "hypothesis" or version.modality == "hypothesis"
            else "observation"
        )
        items.append({
            "id": row.id, "statement": version.statement, "status": row.status,
            "level": level, "topic_id": version.topic_id,
            "is_semantic_synthesis": version.pipeline_version == PIPELINE,
        })
    return {
        "total": total,
        "next_offset": offset + limit if total > offset + limit else None,
        "items": items,
    }


# ---------------------------------------------------------------------------
# B1: L3 synthesis as an operation handler on the shared job/worker protocol.
# The API no longer calls the provider directly: it creates an authorised job
# that carries the same Manifest/Grant/fence/budget as extraction.
# ---------------------------------------------------------------------------

SYNTH_PIPELINE = "m1-extraction-3"  # reuse ledger policy version for the gate
SYNTH_PROMPT_VERSION = "synthesis-prompt-2"
SYNTH_SCHEMA_VERSION = "synthesis-schema-2"
SYNTH_REDACTION = "alias-redact-1"
SYNTH_BUDGET_DEFAULT = 4000
SYNTH_JOB_TTL = timedelta(minutes=10)


def synthesis_refs(manifest: dict) -> list[dict]:
    """Exact refs the model is allowed to see, from the frozen manifest."""
    refs: list[dict] = []
    for item in [*manifest["support"], *manifest["counter"]]:
        ref = {key: item.get(key) for key in (
            "kind", "source_id", "source_version", "span_start", "span_end",
            "span_hash", "subject", "role", "identity_revision",
            "origin_group", "observed_at", "scene_scope",
        )}
        ref["category"] = "reflection"
        ref["modality"] = "assertion"
        # The worker sends ``input_id`` to the model and the model echoes it in
        # support_ids/counter_ids. Use the same frozen key the settlement
        # validator maps back to refs, so the three ID spaces are one.
        ref["input_id"] = _manifest_ref_key(ref)
        refs.append(ref)
    return refs


async def frozen_payload_view(
    db: AsyncSession, owner: str, refs: list[dict], *,
    recipient: str, budget: int, model_max: int,
) -> tuple[list[dict], object]:
    """The exact redacted items the worker will send, plus the frozen render.

    The render uses the same operation spec and contract values (versions,
    recipient, budget upper bounds) as dispatch, so ``outbound_digest`` is the
    complete execution contract the user authorises (D1), not merely the items.
    """
    from app.services import personal_evidence_policy as policy
    from app.services.intelligence import operations, outbound, tokens
    from app.services.intelligence import source_refs as refs_api

    items: list[dict] = []
    for ref in refs:
        resolved = await refs_api.resolve(db, owner, ref, require_current=True)
        # K21: L3 preview/dispatch share the single evidence read gate.
        gate = await policy.gate_model_evidence(
            db, owner, resolved, action="model_context",
            purpose="self", recipient=recipient,
        )
        if not gate.get("allowed"):
            raise SynthesisError(
                "证据不符合模型使用授权：" + str(gate.get("reason_code") or "not_allowed")
            )
        text = resolved["text"][resolved["span_start"]:resolved["span_end"]]
        # render() applies the redaction policy; pass the exact authorised span
        # so the preview digest equals the worker's dispatch-time digest.
        items.extend(outbound.build_render_items([{**ref, "text": text}]))
    handler = operations.spec(operations.SYNTHESIS_OPERATION)
    base = outbound.render(
        handler.system_prompt, items, schema=handler.schema,
        redaction_policy=outbound.REDACTION_POLICY,
    )
    input_upper = tokens.estimate_messages_tokens(base.messages, handler.schema)
    output_upper = tokens.output_upper_bound(
        model_max=model_max, budget_remaining=max(0, budget - input_upper),
    )
    rendered = outbound.render(
        handler.system_prompt, items, schema=handler.schema,
        redaction_policy=outbound.REDACTION_POLICY,
        operation=handler.name, prompt_version=handler.prompt_version,
        schema_version=handler.schema_version, pipeline_version=handler.pipeline_version,
        recipient=recipient, input_upper_bound=input_upper,
        output_upper_bound=output_upper,
    )
    return items, rendered, input_upper, output_upper


async def authorization_preview(
    db: AsyncSession, owner: str, topic_id: str, *, target: dict,
    report: dict | None = None, budget: int = SYNTH_BUDGET_DEFAULT,
    token_id: str | None = None,
) -> dict:
    """Read-only L3 authorisation preview: real bounded payload + recipient.

    No model call and no write. The returned fingerprint is what the user must
    echo in POST /synthesis to explicitly authorise this exact payload.
    """
    authority = await build_authority(
        db, owner, topic_id, target=target, report=report,
        budget=budget, token_id=token_id,
    )
    manifest = authority["manifest"]
    return {
        "topic_id": topic_id, "topic_label": authority["manifest_view"]["topic_label"],
        "fingerprint": authority["fingerprint"], "recipient": authority["recipient"],
        "budget": budget,
        "support_count": len(manifest["support"]), "counter_count": len(manifest["counter"]),
        "findings": manifest["findings"], "is_semantic_synthesis": False,
        # The user authorises exactly the redacted items the worker will send.
        # ``evidence`` is the masked, reviewable view; the digest binds the
        # complete execution contract (D1).
        "payload": authority["payload"], "payload_digest": authority["payload_digest"],
        "evidence": authority.get("evidence") or [],
        "evidence_digest": authority.get("evidence_digest"),
        "input_upper_bound": authority.get("input_upper_bound"),
        "output_upper_bound": authority.get("output_upper_bound"),
        "reserve_upper_bound": (
            (authority.get("input_upper_bound") or 0)
            + (authority.get("output_upper_bound") or 0)
        ),
        "expires_in_seconds": int(SYNTH_JOB_TTL.total_seconds()),
        "note": "只读授权预览；实际综合由统一任务队列在授权后执行。",
    }


async def build_authority(
    db: AsyncSession, owner: str, topic_id: str, *, target: dict,
    report: dict | None = None, budget: int = SYNTH_BUDGET_DEFAULT,
    token_id: str | None = None,
) -> dict:
    """Build the frozen L3 authority shared by first grant and re-authorisation.

    One function yields the manifest, exact refs, payload digest and fingerprint
    so both operations bind the identical payload/scope contract.
    """
    from app.runtime.store import DELETION, read_scope
    from app.services.intelligence import fingerprints as fp
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner, persist=False)
    except migration_service.OwnerMigrationRequired as exc:
        raise SynthesisError(str(exc)) from exc
    try:
        require_capability(target, "L3", report=report)
    except CapabilityError as exc:
        raise SynthesisError(str(exc)) from exc
    if not 500 <= budget <= 100_000:
        raise SynthesisError("预算超出允许范围")
    manifest = await build_manifest(db, owner, topic_id)
    refs = synthesis_refs(manifest)
    if not refs:
        raise SynthesisError("没有可综合的精确证据")
    recipient = fp.model_fingerprint(target)
    payload, rendered, input_upper, output_upper = await frozen_payload_view(
        db, owner, refs, recipient=recipient, budget=budget,
        model_max=int((target or {}).get("max_output_tokens") or 600),
    )
    payload_digest_value = rendered.outbound_digest
    deletion_epoch = await read_scope(db, owner, DELETION)
    manifest_view = {
        "topic_id": manifest["topic_id"], "topic_label": manifest["topic_label"],
        "topic_revision": manifest.get("topic_revision"),
        "findings": manifest["findings"],
        "support_ids": [_manifest_ref_key(item) for item in manifest["support"]],
        "counter_ids": [_manifest_ref_key(item) for item in manifest["counter"]],
        "independent": manifest["independent"],
    }
    fingerprint = fp.authorization_fingerprint(
        owner, target_refs=refs, purpose="self", budget=budget, level="L3",
        token_id=token_id, recipient=recipient, pipeline_version=SYNTH_PIPELINE,
        prompt_version=SYNTH_PROMPT_VERSION, schema_version=SYNTH_SCHEMA_VERSION,
        deletion_epoch=deletion_epoch, mode="synthesis",
        payload_digest=payload_digest_value,
    )
    return {
        "refs": refs, "manifest": manifest, "manifest_view": manifest_view,
        "recipient": recipient, "deletion_epoch": deletion_epoch,
        "payload": payload, "payload_digest": payload_digest_value,
        "fingerprint": fingerprint,
        "evidence": rendered.items,
        "evidence_digest": rendered.evidence_digest,
        "input_upper_bound": input_upper,
        "output_upper_bound": output_upper,
    }


async def reauthorize_job(
    db: AsyncSession, owner: str, job, *, target: dict, fingerprint: str,
    budget: int, token_id: str | None = None, report: dict | None = None,
) -> dict:
    """Re-authorise an L3 synthesis job under a fresh frozen manifest."""
    from app.models.intelligence_job import IntelligenceUnit
    from app.services.intelligence import segment as segmenter

    if job.operation != "synthesis" or job.level != "L3":
        raise SynthesisError("该任务不是 L3 综合任务")
    topic_id = (job.selection or {}).get("topic_id")
    if not topic_id:
        raise SynthesisError("任务缺少综合主题，无法重新授权")
    authority = await build_authority(
        db, owner, topic_id, target=target, report=report,
        budget=budget, token_id=token_id,
    )
    if authority["fingerprint"] != fingerprint:
        raise SynthesisError("资料、接收方或预算已变化，请重新预览并确认")
    now = datetime.now(UTC)
    job.token_id = token_id
    job.authorization_fingerprint = authority["fingerprint"]
    job.fingerprint = authority["fingerprint"]
    job.target_fingerprint = authority["recipient"]
    # Keep the L3-specific manifest/digest; do not replace the whole snapshot.
    job.target_snapshot = {
        "target_refs": authority["refs"],
        "synthesis": authority["manifest_view"],
        "manifest_hash": authority["manifest"]["manifest_hash"],
        "payload_digest": authority["payload_digest"],
    }
    job.selection = {**(job.selection or {}), "topic_id": topic_id, "mode": "synthesis"}
    job.purpose, job.level, job.budget = "self", "L3", budget
    job.deletion_epoch = authority["deletion_epoch"]
    job.authorization_expiry = now + SYNTH_JOB_TTL
    job.execution_state = "queued"
    job.revision += 1
    job.review_state, job.billing_state = "none", "available"
    await db.execute(
        update(IntelligenceUnit)
        .where(
            IntelligenceUnit.job_id == job.id,
            IntelligenceUnit.authorized_revision < job.revision,
            IntelligenceUnit.status.in_((
                "queued", "paused", "expired", "needs_reauthorize", "leased",
            )),
        )
        .values(status="superseded", lease_id=None, lease_until=None, fence="")
    )
    ck = segmenter.coverage_key(
        owner, target_refs=authority["refs"], context_refs=[], level="L3",
        purpose="self", pipeline_version=SYNTH_PIPELINE,
        prompt_version=SYNTH_PROMPT_VERSION, schema_version=SYNTH_SCHEMA_VERSION,
        model_fingerprint=authority["recipient"],
        redaction_policy=SYNTH_REDACTION, mode="synthesis",
    )
    db.add(IntelligenceUnit(
        id=str(uuid4()), job_id=job.id, user_id=owner, position=0,
        authorized_revision=job.revision, target_refs=authority["refs"],
        context_refs=[], context_hash=ck, coverage_key=ck,
        reserve_estimate=authority["input_upper_bound"] + authority["output_upper_bound"],
        reserve_upper_bound=authority["input_upper_bound"] + authority["output_upper_bound"],
        evidence_digest=authority["evidence_digest"],
        outbound_digest=authority["payload_digest"],
        input_upper_bound=authority["input_upper_bound"],
        output_upper_bound=authority["output_upper_bound"],
        status="queued", fence="", created_at=now,
    ))
    await db.flush()
    return {"id": job.id, "revision": job.revision,
            "fingerprint": job.authorization_fingerprint}


async def prepare_job(
    db: AsyncSession, owner: str, topic_id: str, *, target: dict,
    report: dict | None = None, request_key: str, budget: int = SYNTH_BUDGET_DEFAULT,
    token_id: str | None = None, expected_fingerprint: str | None = None,
) -> dict:
    """Gate, bound and authorise an L3 synthesis without any model call.

    Returns a view of the created IntelligenceJob. The frozen topic manifest is
    stored in ``target_snapshot['synthesis']`` so the worker's synthesis handler
    can validate model IDs against the exact snapshot at settle time.
    """
    from uuid import uuid4

    from app.models.intelligence_job import IntelligenceJob, IntelligenceUnit
    from app.runtime.store import check_write_scope
    from app.services.intelligence import segment as segmenter

    await check_write_scope(db, owner)
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner)
    except migration_service.OwnerMigrationRequired as exc:
        raise SynthesisError(str(exc)) from exc
    authority = await build_authority(
        db, owner, topic_id, target=target, report=report,
        budget=budget, token_id=token_id,
    )
    refs = authority["refs"]
    manifest = authority["manifest"]
    manifest_view = authority["manifest_view"]
    recipient = authority["recipient"]
    deletion_epoch = authority["deletion_epoch"]
    payload_digest_value = authority["payload_digest"]
    auth_fp = authority["fingerprint"]
    if expected_fingerprint is not None and expected_fingerprint != auth_fp:
        raise SynthesisError("授权预览已变化，请重新预览并授权")
    now = datetime.now(UTC)
    existing = await db.scalar(
        select(IntelligenceJob).where(
            IntelligenceJob.user_id == owner, IntelligenceJob.request_key == request_key
        )
    )
    if existing is not None:
        # K28: replay only for the identical authorisation/topic, never a
        # silently different request that reused the key.
        if (
            existing.operation != "synthesis"
            or existing.authorization_fingerprint != auth_fp
            or (existing.selection or {}).get("topic_id") != topic_id
        ):
            raise SynthesisError("该请求键已用于不同的综合授权，请使用新的请求键")
        return {"job_id": existing.id, "fingerprint": existing.authorization_fingerprint,
                "replayed": True, "topic_id": topic_id}
    job = IntelligenceJob(
        id=str(uuid4()), user_id=owner, request_key=request_key,
        fingerprint=auth_fp, authorization_fingerprint=auth_fp,
        level="L3", operation="synthesis", mode="synthesis", purpose="self",
        target_fingerprint=recipient,
        target_snapshot={"target_refs": refs, "synthesis": manifest_view,
                         "manifest_hash": manifest["manifest_hash"],
                         "payload_digest": payload_digest_value},
        policy=SYNTH_PIPELINE, prompt_version=SYNTH_PROMPT_VERSION,
        # The dispatch guard recomputes the fingerprint from these stored
        # fields; they must match the ones used for auth_fp above.
        schema_version=SYNTH_SCHEMA_VERSION, pipeline_version=SYNTH_PIPELINE,
        selection={"topic_id": topic_id, "mode": "synthesis"},
        manifest_hash=manifest["manifest_hash"],
        token_id=token_id, authorization_expiry=now + SYNTH_JOB_TTL,
        deletion_epoch=deletion_epoch, execution_state="queued",
        review_state="none", billing_state="available", revision=1,
        budget=budget, created_at=now,
    )
    db.add(job)
    await db.flush()
    ck = segmenter.coverage_key(
        owner, target_refs=refs, context_refs=[], level="L3", purpose="self",
        pipeline_version=SYNTH_PIPELINE, prompt_version=SYNTH_PROMPT_VERSION,
        schema_version=SYNTH_SCHEMA_VERSION, model_fingerprint=recipient,
        redaction_policy=SYNTH_REDACTION, mode="synthesis",
    )
    db.add(IntelligenceUnit(
        id=str(uuid4()), job_id=job.id, user_id=owner, position=0,
        authorized_revision=1, target_refs=refs, context_refs=[],
        context_hash=ck, coverage_key=ck,
        reserve_estimate=authority["input_upper_bound"] + authority["output_upper_bound"],
        reserve_upper_bound=authority["input_upper_bound"] + authority["output_upper_bound"],
        evidence_digest=authority["evidence_digest"],
        outbound_digest=authority["payload_digest"],
        input_upper_bound=authority["input_upper_bound"],
        output_upper_bound=authority["output_upper_bound"],
        status="queued", fence="", created_at=now,
    ))
    await db.flush()
    return {"job_id": job.id, "fingerprint": auth_fp, "replayed": False, "topic_id": topic_id}


async def publish_from_job(
    db: AsyncSession, owner: str, job, unit, output: dict,
) -> dict:
    """Settlement handler: validate model IDs against the frozen manifest and store."""
    snapshot = job.target_snapshot or {}
    manifest_view = snapshot.get("synthesis") or {}
    support_ids = set(manifest_view.get("support_ids") or [])
    counter_ids = set(manifest_view.get("counter_ids") or [])
    chosen_support = list(dict.fromkeys(output.get("support_ids") or []))
    chosen_counter = list(dict.fromkeys(output.get("counter_ids") or []))
    if not set(chosen_support) <= support_ids or not set(chosen_counter) <= counter_ids:
        raise SynthesisError("综合引用了快照外或角色错误的证据")
    if not chosen_support:
        raise SynthesisError("综合观察缺少支持证据")
    statement = str(output.get("statement") or "").strip()
    if not statement or len(statement) > 1200:
        raise SynthesisError("综合陈述无效")
    level = output.get("level", "hypothesis")
    if level not in ("observation", "hypothesis"):
        level = "hypothesis"
    # K24: re-verify the current topic snapshot, membership and Finding
    # revisions before publishing. Stale synthesis may remain as history but
    # must never be written as a current conclusion.
    topic_id = manifest_view.get("topic_id")
    topic = await db.scalar(
        select(PersonalTopic).where(
            PersonalTopic.user_id == owner,
            PersonalTopic.topic_id == topic_id,
            PersonalTopic.status == "active",
        ).order_by(PersonalTopic.revision.desc()).limit(1)
    )
    if topic is None:
        raise SynthesisError("综合主题已变化，请重新预览并授权")
    expected_revision = manifest_view.get("topic_revision")
    if expected_revision is not None and topic.revision != expected_revision:
        raise SynthesisError("综合主题版本已变化，请重新预览并授权")
    from app.services.intelligence import topics as topic_service

    memberships = await topic_service.active_memberships(db, owner, topic_id=topic_id)
    for item in manifest_view.get("findings") or []:
        finding_id = item.get("finding_id")
        revision = item.get("revision")
        finding = await db.get(PersonalFinding, finding_id, populate_existing=True)
        version = await db.get(
            PersonalFindingVersion, (finding_id, revision), populate_existing=True,
        )
        if (
            finding is None or finding.user_id != owner
            or finding.status not in ("needs_review", "confirmed")
            or finding.current_revision != revision
            or version is None or version.rejected
            or version.known_to is not None
            or version.pipeline_version in (PIPELINE, LOCAL_PIPELINE)
            or memberships.get(finding_id) != topic_id
        ):
            raise SynthesisError("综合所依据的认知或主题归属已变化，请重新预览并授权")
    # Independent is recomputed on the ACTUALLY adopted support subset. Map
    # IDs back to exact frozen ref dicts; never lose subject/span via a string.
    ref_by_key = {_manifest_ref_key(item): item for item in snapshot.get("target_refs", [])}
    adopted_support = [ref_by_key[key] for key in chosen_support if key in ref_by_key]
    adopted_counter = [ref_by_key[key] for key in chosen_counter if key in ref_by_key]
    # K21: re-verify every ADOPTED source under the current gate and the single
    # evidence policy before publishing; a revoked/changed source blocks output.
    from app.services import personal_evidence_policy as policy
    from app.services.intelligence import source_refs as refs_api

    for adopted in [*adopted_support, *adopted_counter]:
        try:
            resolved = await refs_api.resolve(db, owner, adopted, require_current=True)
        except (refs_api.RefError, ValueError, KeyError, TypeError) as exc:
            raise SynthesisError("综合采用的证据已变化或不可用") from exc
        gate = await policy.gate_model_evidence(
            db, owner, resolved, action="model_context", purpose="self",
            recipient=job.target_fingerprint,
        )
        if not gate.get("allowed"):
            raise SynthesisError(
                "综合采用的证据不符合使用授权：" + str(gate.get("reason_code") or "not_allowed")
            )
    independent = _adopted_independent(chosen_support, ref_by_key)
    manifest = {
        "topic_id": manifest_view.get("topic_id"),
        "manifest_hash": snapshot.get("manifest_hash"),
        # Only the model-adopted subset is stored; never the whole manifest.
        "support": adopted_support,
        "counter": adopted_counter,
        "independent": independent,
    }
    limitations = [str(item) for item in (output.get("limitations") or [])][:5]
    questions = [str(item) for item in (output.get("question_candidates") or [])][:5]
    level, limitations, questions, _caveats = _apply_evidence_caveats(
        level=level,
        adopted_independent=independent,
        support_count=len(chosen_support),
        counter_ids=list(counter_ids),
        adopted_counter=chosen_counter,
        limitations=limitations,
        questions=questions,
    )
    scope = output.get("scope")
    return await _store_observation(
        db, owner, manifest, statement, level=level,
        limitation="; ".join(limitations) or "基于所选快照；当前适用性待用户确认。",
        questions=questions,
        pipeline=PIPELINE,
        effect_key=f"synthesis-job:{job.id}:{unit.id}",
        scope=scope if isinstance(scope, dict) else None,
    )
