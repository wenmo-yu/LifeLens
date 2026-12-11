"""Question-driven, local candidate recall for the personal assistant (M3/J4).

Candidates are deterministic projections of material the user is allowed to see.
No model call, no remote ordering and no implicit full-library access happen here.
The returned package is a proposal for the user to edit and explicitly authorize.
"""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.runtime.agent import personal_tools
from app.services import personal_dependency as dependency
from app.services import personal_profile as profile
from app.services import personal_source_review as review

PIPELINE = "assistant-candidate-recall-1"
MAX_CANDIDATES = 12
_TERM = re.compile(r"[\w\u4e00-\u9fff]{2,}")


def _terms(query: str) -> list[str]:
    """Latin tokens plus Chinese bigrams, so '学习时间' can find '学习'."""
    values: list[str] = []
    for token in _TERM.findall(query.casefold()):
        values.append(token)
        if any("\u4e00" <= char <= "\u9fff" for char in token) and len(token) > 2:
            values.extend(token[index:index + 2] for index in range(len(token) - 1))
    return list(dict.fromkeys(values))


def _text(item: dict) -> str:
    return str(item.get("source_excerpt") or item.get("label") or "")


async def _claim_details(db, owner: str, items: list[dict], purpose: str) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for item in items:
        identifier = str(item["id"])
        version = item.get("revision")
        try:
            claims = await profile.selected_claims(
                db, owner, [identifier], purpose,
                {identifier: version} if isinstance(version, int) else None,
            )
        except (LookupError, ValueError):
            continue
        if not claims or not profile.allows_purpose(claims[0], purpose):
            continue
        claim = profile.for_context(claims[0])
        statement = claim.value.get("text") or claim.excerpt or ""
        result[identifier] = {
            "statement": str(statement),
            "source_refs": list(claim.source_refs or []),
            "valid_from": claim.valid_from.isoformat() if claim.valid_from else None,
            "valid_to": claim.valid_to.isoformat() if claim.valid_to else None,
            "supersedes": claim.supersedes_id,
        }
    superseded = {
        str(item["supersedes"]) for item in result.values() if item["supersedes"]
    }
    for identifier, item in result.items():
        item["superseded"] = identifier in superseded
        item.pop("supersedes")
    return result


async def recommend(
    db: AsyncSession,
    owner: str,
    *,
    query: str,
    purpose: str = "self",
    limit: int = MAX_CANDIDATES,
    topic_key: str | None = None,
) -> dict:
    """Recall a balanced, editable set of currently usable personal sources."""
    query = query.strip()
    if not query or len(query) > 200:
        raise ValueError("问题内容无效")
    if purpose not in {"self", "planning"}:
        raise ValueError("该用途不支持助手候选推荐")
    if not 1 <= limit <= MAX_CANDIDATES:
        raise ValueError("候选数量无效")
    # Local recall does its own token/bigram scoring; the generic source search
    # only supplies currently usable, paginated domain material.
    raw = await personal_tools.search_personal_sources(
        db, owner,
        {"query": "", "purpose": purpose, "offset": 0, "limit": personal_tools.MAX_SEARCH},
        None,
    )
    claims = await _claim_details(
        db, owner,
        [item for item in raw["items"] if item["source_type"] == "claim"], purpose,
    )
    pending = await review.pending_ids(db, owner)
    terms = _terms(query)
    today = date.today()
    candidates: list[dict] = []
    seen_text: set[str] = set()
    per_group: dict[str, int] = {}
    for item in raw["items"]:
        kind = item["source_type"]
        identifier = str(item["id"])
        if identifier in pending.get(kind, set()):
            continue
        text = _text(item)
        if not text:
            continue
        if kind == "claim":
            details = claims.get(identifier)
            if details is None:
                continue
            text = details["statement"] or text
            counter = details["superseded"] or bool(details["valid_to"])
            source_refs = details["source_refs"]
            version = item.get("revision")
        else:
            if not await dependency.active(db, owner, kind, identifier):
                continue
            counter = kind == "decision" and bool(item.get("valid_to"))
            source_refs = [f"{kind}:{identifier}"]
            version = item.get("revision")
        if text in seen_text:
            continue
        lowered = text.casefold()
        hits = sum(1 for term in terms if term in lowered)
        score = min(8, hits * 2) + (3 if query.casefold() in lowered else 0)
        score += 2 if counter else 0
        score += 1 if kind in {"goal", "decision"} else 0
        if topic_key and topic_key.casefold() in f"{item.get('label')} {text}".casefold():
            score += 2
        if not terms and kind == "claim":
            score += 1
        group = f"{kind}:{item.get('label')}"
        if per_group.get(group, 0) >= 2:
            continue
        seen_text.add(text)
        per_group[group] = per_group.get(group, 0) + 1
        reasons = []
        if hits:
            reasons.append(f"与问题匹配 {hits} 个关键词")
        if counter:
            reasons.append("包含相反或时间受限的陈述")
        if kind in {"goal", "decision"}:
            reasons.append("与当前目标或决策相关")
        if not reasons:
            reasons.append("已确认且与问题同属一个主题")
        candidates.append({
            "source_type": kind,
            "id": identifier,
            "revision": version,
            "label": item.get("label"),
            "statement": text[:400],
            "version": str(version) if version is not None else None,
            "source_refs": source_refs,
            "valid_from": item.get("valid_at"),
            "valid_to": item.get("valid_to"),
            "purpose": purpose,
            "privacy_scope": item.get("privacy_scope"),
            "includes_body": True,
            "counter_evidence": counter,
            "score": score,
            "why": reasons,
            "selected": False,
        })
    # Balanced ordering: exact query hits first, then counter-evidence, then
    # deterministic id order. Duplicate statements were removed above.
    candidates.sort(key=lambda item: (
        -item["score"], not item["counter_evidence"],
        item["source_type"], item["id"],
    ))
    selected = candidates[:limit]
    by_kind: dict[str, list[str]] = {}
    versions: dict[str, int] = {}
    for item in selected:
        if item["source_type"] == "claim" and isinstance(item["revision"], int):
            versions[item["id"]] = item["revision"]
        by_kind.setdefault(item["source_type"] + "_ids", []).append(item["id"])
    return {
        "level": "local_aggregation",
        "pipeline": PIPELINE,
        "is_semantic_synthesis": False,
        "query": query,
        "purpose": purpose,
        "purpose_date": today.isoformat(),
        "candidates": selected,
        "total": len(candidates),
        "suggested_selection": {
            "purpose": purpose,
            **by_kind,
            "claim_versions": versions,
            "budget": 4000,
        },
        "note": "本地确定性召回，仍须用户编辑并显式授权才能外发。",
    }
