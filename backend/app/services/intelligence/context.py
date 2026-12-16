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
    # D1: score the FULL currently-usable candidate pool across bounded pages,
    # then truncate. An early single-page cut let relevant material outside the
    # first page never compete. Pages and total pool are explicitly bounded.
    page_size = personal_tools.MAX_SEARCH
    max_pool = page_size * 8
    pool: list[dict] = []
    pages_scanned = 0
    available_total = 0
    has_more = False
    for offset in range(0, max_pool, page_size):
        page = await personal_tools.search_personal_sources(
            db, owner,
            {"query": "", "purpose": purpose, "offset": offset, "limit": page_size},
            None,
        )
        pages_scanned += 1
        available_total = max(available_total, int(page.get("total") or 0))
        pool.extend(page["items"])
        has_more = bool(page.get("next_offset"))
        if not has_more:
            break
    # K25: never imply full-library recall. The scan is a bounded pool over
    # currently usable/purpose-allowed sources, and callers/UI must show that.
    truncated = bool(has_more and len(pool) >= max_pool)
    claim_items = [item for item in pool if item["source_type"] == "claim"]
    claims = await _claim_details(db, owner, claim_items, purpose)
    pending = await review.pending_ids(db, owner)
    terms = _terms(query)
    today = date.today()
    scored: list[dict] = []
    for item in pool:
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
            # D1: counter-evidence comes from a real supersede relation, never
            # from a validity end date (a time-bounded statement is not a counter).
            counter = bool(details["superseded"])
            source_refs = details["source_refs"]
            version = item.get("revision")
        else:
            if not await dependency.active(db, owner, kind, identifier):
                continue
            counter = False
            source_refs = [f"{kind}:{identifier}"]
            version = item.get("revision")
        lowered = text.casefold()
        hits = sum(1 for term in terms if term in lowered)
        exact = query.casefold() in lowered
        score = min(8, hits * 2) + (3 if exact else 0)
        score += 2 if counter else 0
        score += 1 if kind in {"goal", "decision"} else 0
        if topic_key and topic_key.casefold() in f"{item.get('label')} {text}".casefold():
            score += 2
        if not terms and kind == "claim":
            score += 1
        reasons: list[str] = []
        if exact:
            reasons.append("与问题精确匹配")
        elif hits:
            reasons.append(f"与问题匹配 {hits} 个关键词")
        if counter:
            reasons.append("已被更新的陈述取代，作为反例供核对")
        if kind in {"goal", "decision"}:
            reasons.append("与当前目标或决策相关")
        if topic_key and topic_key.casefold() in f"{item.get('label')} {text}".casefold():
            reasons.append("与当前主题相关")
        if not reasons:
            # D1: no fabricated relevance when nothing matched.
            reasons.append("当前可用来源，与问题未见明确关键词或主题匹配")
        scored.append({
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
            # D1: equivalence key for duplicate grouping (semantic text + scope
            # + source kind). Text equality alone was removed before scoring.
            # Deduplication keeps scope/validity/time in the key so two
            # identical statements with different time scopes or relevance are
            # NOT silently collapsed into one (K25).
            "dedupe_key": "|".join([
                kind, text.strip().casefold(), str(item.get("label") or ""),
                str(item.get("valid_at") or ""), str(item.get("valid_to") or ""),
                str(item.get("privacy_scope") or ""),
            ]),
            "scope": {
                "label": item.get("label"),
                "valid_from": item.get("valid_at"),
                "valid_to": item.get("valid_to"),
                "known_at": item.get("known_at"),
                "time_basis": item.get("time_basis"),
                "purpose": purpose,
                "privacy_scope": item.get("privacy_scope"),
            },
        })
    # Balanced ordering: exact hits first, then counter-evidence, then id.
    scored.sort(key=lambda item: (
        -item["score"], not item["counter_evidence"],
        item["source_type"], item["id"],
    ))
    # D1: deduplicate AFTER scoring, keeping the whole duplicate group visible
    # via duplicate_group so equally-valid sources of different origin/scope are
    # not silently dropped. Group cap still keeps the result bounded/balanced.
    candidates: list[dict] = []
    group_members: dict[str, list[str]] = {}
    for item in scored:
        group_members.setdefault(item["dedupe_key"], []).append(item["id"])
    per_group: dict[str, int] = {}
    seen_groups: set[str] = set()
    deduplicated_count = 0
    for item in scored:
        key = item["dedupe_key"]
        if key in seen_groups:
            deduplicated_count += 1
            continue
        group = f"{item['source_type']}:{item.get('label')}"
        # Keep up to four distinct scoped statements per label so relevance
        # and time scope are not lost to an arbitrary two-per-label cut.
        if per_group.get(group, 0) >= 4:
            continue
        item["duplicate_group"] = group_members.get(key, [item["id"]])
        seen_groups.add(key)
        per_group[group] = per_group.get(group, 0) + 1
        candidates.append(item)
    selected = candidates[:limit]
    for item in selected:
        item.pop("dedupe_key", None)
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
        # Explicit, honest recall range for the UI: local keyword matching over
        # a bounded pool of currently usable sources, not the whole history.
        "search_scope": {
            "mode": "local_keyword",
            "is_semantic_search": False,
            "source_types": ["record", "claim", "goal", "decision", "career"],
            "page_size": page_size,
            "max_pool": max_pool,
            "pages_scanned": pages_scanned,
            "scanned": len(pool),
            "available_total": available_total,
            "truncated": truncated,
            "deduplicated": deduplicated_count,
            "returned": len(selected),
            "limit": limit,
            "date_scope": "不限日期，仅当前有效且用途允许的来源",
            "excludes_pending_review": True,
            "note": (
                "本地关键词匹配，仅扫描当前可用、有权限的来源池（有界分页）；"
                "不检索待核对/已撤回来源，不代表全部历史资料，也不等同于语义理解。"
            ),
        },
        "suggested_selection": {
            "purpose": purpose,
            **by_kind,
            "claim_versions": versions,
            "budget": 4000,
        },
        "note": "本地确定性召回，仍须用户编辑并显式授权才能外发。",
    }


# ---------------------------------------------------------------------------
# K29: unified home for the deterministic balanced context (old facade
# ``intelligence_assistant`` only delegates here). Reads confirmed Claims
# through the single profile Gate; no duplicate authority is introduced.
# ---------------------------------------------------------------------------
BALANCED_PIPELINE = "assistant-balanced-context-1"


def _balanced_statement(value: dict) -> str:
    text = value.get("text")
    return text if isinstance(text, str) else ""


async def balanced_context(
    db, owner: str, *, claim_ids: list[str], purpose: str = "self",
) -> dict:
    """在选中范围内按主题构造去重的支持/反例平衡视图。"""
    from collections import defaultdict

    from app.services import personal_profile as profile

    claims = []
    for identifier in dict.fromkeys(claim_ids):
        try:
            claims.extend(await profile.selected_claims(db, owner, [identifier], purpose, None))
        except LookupError:
            continue
    grouped: dict[str, list] = defaultdict(list)
    for item in claims:
        if profile.allows_purpose(item, purpose):
            grouped[item.subject_key].append(item)

    topics = []
    for key in sorted(grouped):
        rows = grouped[key]
        support_by_text: dict[str, dict] = {}
        for item in rows:
            text = _balanced_statement(item.value)
            if not text:
                continue
            entry = support_by_text.setdefault(text, {
                "claim_id": item.id,
                "revision": item.revision,
                "statement": text,
                "source_refs": [],
                "valid_from": item.valid_from.isoformat() if item.valid_from else None,
            })
            for ref in item.source_refs or []:
                if ref not in entry["source_refs"]:
                    entry["source_refs"].append(ref)
        text_by_id = {item.id: _balanced_statement(item.value) for item in rows}
        superseded_ids = {
            item.supersedes_id for item in rows
            if item.supersedes_id and item.supersedes_id in text_by_id
        }
        counter: dict[str, dict] = {}
        for item in rows:
            text = text_by_id[item.id]
            if not text:
                continue
            if item.id in superseded_ids or item.valid_to is not None:
                counter.setdefault(text, {
                    "claim_id": item.id, "revision": item.revision, "statement": text,
                    "source_refs": list(item.source_refs or []),
                })
        topics.append({
            "topic_key": key,
            "support_statements": [support_by_text[text] for text in support_by_text],
            "counter_statements": [counter[text] for text in counter],
        })
    return {
        "level": "local_aggregation",
        "pipeline": BALANCED_PIPELINE,
        "is_semantic_synthesis": False,
        "purpose": purpose,
        "note": "已选陈述的去重平衡视图；反例与支持分离，不代表语义综合。",
        "topics": topics,
    }
