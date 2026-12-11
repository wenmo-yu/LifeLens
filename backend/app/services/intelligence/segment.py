"""M1.3 versioned segmentation and coverage keys.

Segments group canonical source refs by logical source (group key), ordered by
stable id and position. The coverage key is a complete hash of the ordered
manifest so a context/model/policy change never reuses stale coverage.
"""

from __future__ import annotations

import hashlib
import json


def coverage_key(
    owner: str,
    *,
    target_refs: list[dict],
    context_refs: list[dict],
    level: str,
    purpose: str,
    pipeline_version: str,
    prompt_version: str,
    schema_version: str,
    model_fingerprint: str,
    redaction_policy: str,
    mode: str = "incremental",
) -> str:
    payload = {
        "owner": owner,
        "mode": mode,
        "target": [_ref_fingerprint(ref) for ref in target_refs],
        "context": [_ref_fingerprint(ref) for ref in context_refs],
        "level": level,
        "purpose": purpose,
        "pipeline": pipeline_version,
        "prompt": prompt_version,
        "schema": schema_version,
        "model": model_fingerprint,
        "redaction": redaction_policy,
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def _ref_fingerprint(ref: dict) -> list:
    return [
        ref.get("kind"),
        ref.get("source_id"),
        ref.get("source_version"),
        str(ref.get("identity_revision") or ""),
        ref.get("span_start"),
        ref.get("span_end"),
        ref.get("span_hash"),
        ref.get("role", "support"),
    ]


def segment(refs: list[dict], *, max_refs: int = 12) -> list[dict]:
    """Split ordered refs into bounded segments, grouped by logical source."""
    if not refs:
        return []
    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    for ref in refs:
        key = str(ref.get("group_key") or ref.get("source_id") or "default")
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(ref)
    segments: list[dict] = []
    for key in order:
        items = sorted(
            groups[key],
            key=lambda r: (str(r.get("source_id") or ""), int(r.get("span_start") or 0)),
        )
        for start in range(0, len(items), max_refs):
            segments.append({"group_key": key, "refs": items[start:start + max_refs]})
    return segments
