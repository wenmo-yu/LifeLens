"""Single read gate for every evidence consumer.

The resolver never grants business use by default. Every caller states an
action; only explicitly authorised, currently valid material passes.
"""

from app.schemas.personal_evidence import EvidenceRef, EvidenceUse
from app.services import evidence_registry as registry
from app.services import personal_dependency as dependency

_LOCAL = {"local_view", "review_evidence"}
_MODEL = {"model_context", "model_self_evidence"}
_BUSINESS = {"assistant", "planning", "review", "export"}


_EDGE_KINDS = {
    "chat-insight": "chat_insight", "interview": "interview_answer",
    "review-feedback": "review_feedback", "import-item": "import_item",
}


async def _edge_refs(db, owner: str, source_refs: list | None) -> list[dict]:
    """Turn persisted string refs into exact nodes for the dependency gate."""
    from sqlalchemy import select

    from app.models.personal_profile import PersonalImportMessage

    refs: list[dict] = []
    for ref in source_refs or []:
        if not isinstance(ref, str) or ref.startswith("manual:") or ref.startswith("finding:"):
            continue
        kind, _, rest = ref.partition(":")
        source_id, _, version = rest.partition(":")
        if not kind or not source_id:
            continue
        if kind in ("import-item", "import"):
            batch, _, identity = source_id.partition(":")
            row = await db.scalar(
                select(PersonalImportMessage).where(
                    PersonalImportMessage.identity == identity,
                    PersonalImportMessage.batch_id == batch,
                ).limit(1)
            )
            if row is None:
                continue
            source_id, version = row.id, row.content_version
        refs.append({
            "kind": _EDGE_KINDS.get(kind, kind),
            "source_id": source_id,
            "source_version": version or "1",
        })
    return refs


def _result(source: dict, action: str, allowed: bool, reason: str | None, excerpt: str) -> dict:
    # K08: a denied result must never carry the body back to the caller, even
    # when the resolver produced excerpts for local review.
    result = {
        "status": source.get("status", "active"),
        "allowed": allowed,
        "reason_code": reason,
        "current_version": source.get("source_version"),
        "source_version": source.get("source_version"),
        "entity_revision": source.get("entity_revision"),
        "evidence_revision": source.get("evidence_revision"),
        "source_generation": source.get("source_generation"),
        "subject": source.get("subject", "unknown"),
        "privacy_scope": source.get("privacy_scope", "private"),
        "allowed_purposes": source.get("allowed_purposes", []),
        "observed_at": source.get("observed_at"),
        "known_at": source.get("known_at"),
        "excerpt": excerpt if allowed else "",
        "kind": source.get("kind"),
        "source_id": source.get("source_id"),
        "claim_id": source.get("claim_id"),
        "excerpts": source.get("excerpts", []) if allowed else [],
    }
    if not allowed:
        result["excerpt"] = ""
        result["excerpts"] = []
    return result


async def resolve_ref(db, owner: str, ref: EvidenceRef, use: EvidenceUse) -> dict:
    if not isinstance(ref, EvidenceRef) or not isinstance(use, EvidenceUse):
        raise ValueError("证据引用或使用方式格式无效")
    reference = _reference(ref)
    try:
        source = await registry.resolve(db, owner, reference, use)
    except LookupError:
        return _result({}, use.action, False, "source_unavailable", "")
    # A3: current-use actions may not consume a retained historical version;
    # local history review is the only path allowed to read old versions.
    if (
        source.get("is_current") is False
        and use.action not in _LOCAL
    ):
        return _result(source, use.action, False, "historical_version", "")
    excerpt = source.get("excerpt") or ""
    if source.get("subject") == "other" and use.action in _MODEL | {"model_self_evidence"}:
        return _result(source, use.action, False, "subject_other", "")
    if source.get("subject") == "unknown" and use.action not in _LOCAL:
        return _result(source, use.action, False, "subject_unknown", "")
    if use.action in _BUSINESS | _MODEL:
        purposes = source.get("allowed_purposes") or []
        derived = source.get("kind") in ("claim", "finding", "chat_insight")
        if not source.get("evidence_allowed"):
            return _result(source, use.action, False, "status_not_confirmed", "")
        # Raw material may enter a model call only under a named recipient.
        # Claim purposes must never be treated as a blanket raw-source grant.
        if use.action in _MODEL and not use.recipient_fingerprint:
            return _result(source, use.action, False, "recipient_unspecified", "")
        if use.purpose:
            if derived:
                if use.purpose not in purposes:
                    return _result(source, use.action, False, "purpose_not_allowed", "")
            elif purposes and use.purpose not in purposes:
                return _result(source, use.action, False, "purpose_not_allowed", "")
            elif not purposes and use.purpose != "self":
                return _result(source, use.action, False, "purpose_not_allowed", "")
        if use.action == "export" and use.purpose != "export":
            return _result(source, use.action, False, "export_requires_purpose", "")
        # Every derived node (claim/finding/insight) passes the same exact,
        # complete-input eligibility gate; raw sources have no derivation edges.
        if derived:
            if await dependency.eligibility(
                db, owner, source["kind"], source["source_id"],
                source.get("source_version"),
                persisted_provenance=source.get("provenance"),
                source_refs=source.get("source_refs"),
                refs=await _edge_refs(db, owner, source.get("source_refs")),
            ) != "allowed":
                return _result(source, use.action, False, "dependency_invalid", "")
        elif not await dependency.active(
            db, owner, source["kind"], source["source_id"],
            child_version=source.get("source_version"),
        ):
            return _result(source, use.action, False, "dependency_invalid", "")
        if use.valid_at is not None:
            observed = source.get("observed_at")
            if observed is not None and hasattr(observed, "date"):
                if observed.date() > use.valid_at:
                    return _result(source, use.action, False, "not_yet_valid", "")
    if use.action not in _LOCAL and not excerpt:
        return _result(source, use.action, False, "empty_excerpt", "")
    return _result(source, use.action, True, None, excerpt)


def _reference(ref: EvidenceRef) -> str:
    prefixes = {
        "chat_message": "chat_message",
        "chat_insight": "chat-insight",
        "record": "record",
        "claim": "claim",
        "import_item": "import-item",
        "interview_answer": "interview",
        "finding": "finding",
        "review_feedback": "review_feedback",
    }
    base = prefixes[ref.kind]
    identifier = ref.source_id
    if ref.kind in ("chat_insight", "record", "claim", "finding", "review_feedback"):
        identifier = f"{identifier}:{ref.source_version}"
    if ref.kind == "import_item":
        batch, _, message = ref.source_id.partition(":")
        identifier = f"{batch}:{message}"
    if ref.kind == "interview_answer":
        interview, _, question = ref.source_id.partition(":")
        # R09: the answer revision is part of the evidence identity.
        identifier = f"{interview}:{question}:{ref.source_version}"
    return f"{base}:{identifier}"


def _policy_ref(resolved: dict) -> EvidenceRef:
    """Build the policy's typed ref from an already-resolved canonical source.

    ``source_refs`` identifies import items by their message id while the
    registry addresses them as ``batch:identity``; the origin hint carries that
    pair, so the same exact source is addressed without a second lookup shape.
    """
    kind = str(resolved.get("kind") or "")
    source_id = str(resolved.get("source_id") or "")
    if kind == "import_item":
        hint = str(resolved.get("origin_hint") or "")
        parts = hint.split(":")
        if len(parts) >= 3 and parts[0] == "import":
            source_id = f"{parts[1]}:{parts[2]}"
    return EvidenceRef(
        kind=kind,
        source_id=source_id,
        source_version=str(resolved.get("source_version") or "1"),
        span_start=resolved.get("span_start"),
        span_end=resolved.get("span_end"),
        span_hash=resolved.get("span_hash"),
        subject=resolved.get("subject") if resolved.get("subject") in
        ("self", "other", "unknown") else "unknown",
        identity_revision=resolved.get("identity_revision"),
    )


async def gate_model_evidence(
    db,
    owner: str,
    resolved: dict,
    *,
    action: str = "model_context",
    purpose: str | None = None,
    recipient: str | None = None,
) -> dict:
    """Route an exact resolved source by the SAME read gate as every consumer.

    Analysis preview, dispatch re-verification and L3 synthesis use this so the
    model-egress path is the unified evidence policy (K21), never a parallel
    resolver that skips subject/history/authorisation rules.
    """
    use = EvidenceUse(
        action=action,
        purpose=purpose if purpose in ("self", "planning", "export") else None,
        recipient_fingerprint=recipient,
    )
    return await resolve_ref(db, owner, _policy_ref(resolved), use)


def disabled_result(reason: str) -> dict:
    return _result({}, "local_view", False, reason, "")
