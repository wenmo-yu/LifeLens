"""K12 field-level text provenance for goals, plans and decisions.

Machine-generated text copied from authorised sources must be erasable without
string matching. We record, per text field, the exact source nodes the field
was derived from (as opaque IDs/versions). On privacy erasure the owning domain
clears only those fields and keeps independently authored business skeleton.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

CONTRACT = "k12-field-provenance-v1"
REDACTED_TEXT = "（原内容已随来源删除）"


def normalize_sources(refs: Iterable[dict] | None) -> list[dict]:
    seen: dict[tuple[str, str, str | None], dict] = {}
    for ref in refs or []:
        if not isinstance(ref, dict):
            continue
        kind = str(ref.get("kind") or "")
        identifier = ref.get("id", ref.get("source_id"))
        if not kind or identifier in (None, ""):
            continue
        version = ref.get("version", ref.get("source_version"))
        item = {"kind": kind, "id": str(identifier)}
        if version not in (None, ""):
            item["version"] = str(version)
        seen[(item["kind"], item["id"], item.get("version"))] = item
    return list(seen.values())


def field_entry(
    sources: Iterable[dict] | None, *, origin: str = "model_derived", **extra: Any,
) -> dict:
    return {"origin": origin, "sources": normalize_sources(sources), **extra}


def merge_fields(prior: dict | None, fields: dict[str, dict]) -> dict:
    if isinstance(prior, dict) and prior.get("contract") == CONTRACT:
        document = {
            **prior,
            "fields": dict(prior.get("fields") or {}),
            "redacted": list(prior.get("redacted") or []),
        }
    else:
        document = {"contract": CONTRACT, "fields": {}, "redacted": []}
    for path, entry in fields.items():
        if isinstance(entry, dict) and entry.get("sources"):
            document["fields"][path] = entry
    return document


def matching_sources(provenance: dict | None, grouped: dict[str, set[str]]) -> dict[str, list]:
    result: dict[str, list] = {}
    fields = provenance.get("fields") if isinstance(provenance, dict) else None
    if not isinstance(fields, dict):
        return result
    for path, entry in fields.items():
        sources = entry.get("sources") if isinstance(entry, dict) else None
        if not isinstance(sources, list):
            continue
        hits = [
            source for source in sources
            if isinstance(source, dict)
            and str(source.get("id") or "") in grouped.get(str(source.get("kind") or ""), set())
        ]
        if hits:
            result[path] = hits
    return result


def keep_unchanged(
    prior: dict | None, old_values: dict[str, Any], new_values: dict[str, Any],
) -> dict | None:
    if not isinstance(prior, dict) or prior.get("contract") != CONTRACT:
        return None
    kept = {
        path: entry
        for path, entry in (prior.get("fields") or {}).items()
        if path in old_values and path in new_values and old_values[path] == new_values[path]
    }
    redacted = list(prior.get("redacted") or [])
    if not kept and not redacted:
        return None
    return {**prior, "fields": kept, "redacted": redacted}


def redact_matching(
    provenance: dict | None, grouped: dict[str, set[str]], *, reason: str = "source_erased",
) -> tuple[dict | None, list[str]]:
    if not isinstance(provenance, dict) or provenance.get("contract") != CONTRACT:
        return provenance, []
    hits = matching_sources(provenance, grouped)
    if not hits:
        return provenance, []
    fields = dict(provenance.get("fields") or {})
    redacted = list(provenance.get("redacted") or [])
    for path in sorted(hits):
        entry = fields.pop(path, {}) or {}
        redacted.append({
            "path": path,
            "origin": entry.get("origin") if isinstance(entry, dict) else None,
            "sources": entry.get("sources") if isinstance(entry, dict) else hits[path],
            "reason": reason,
        })
    document = {**provenance, "fields": fields, "redacted": redacted}
    return document, sorted(hits)


def sources_from_inputs(inputs: dict | None) -> list[dict]:
    """Collect source nodes visible in a model preview input snapshot."""
    if not isinstance(inputs, dict):
        return []
    mapping = {
        "claims": "claim", "records": "record", "goals": "goal",
        "decisions": "decision", "career": "career",
    }
    refs: list[dict] = []
    for field, kind in mapping.items():
        for item in inputs.get(field) or []:
            if not isinstance(item, dict) or item.get("id") in (None, ""):
                continue
            ref: dict = {"kind": kind, "id": str(item["id"])}
            version = item.get("revision", item.get("version"))
            if version not in (None, ""):
                ref["version"] = str(version)
            refs.append(ref)
    return normalize_sources(refs)


async def candidate_source_ref(db: AsyncSession, owner: str, source: str) -> dict | None:
    """Map a model-extraction source string to the erasure node identity."""
    from app.models.personal_profile import PersonalImportMessage

    text = str(source or "")
    if text.startswith("import-item:"):
        parts = text.split(":")
        if len(parts) < 3:
            return None
        message_id = parts[2]
        row = await db.get(PersonalImportMessage, message_id)
        if row is None or row.user_id != owner:
            return None
        return {
            "kind": "import_item", "id": message_id,
            "version": str(row.content_version),
        }
    if text.startswith("record:"):
        identifier = text.split(":", 1)[1]
        return {"kind": "record", "id": identifier} if identifier else None
    if text.startswith("interview:"):
        parts = text.split(":")
        if len(parts) < 3:
            return None
        return {"kind": "interview_answer", "id": f"{parts[1]}:{parts[2]}"}
    if ":" in text:
        kind, identifier = text.split(":", 1)
        if kind and identifier:
            return {"kind": kind, "id": identifier}
    return None
