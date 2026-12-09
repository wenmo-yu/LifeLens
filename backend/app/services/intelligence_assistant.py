"""个性化助手的平衡上下文（J4）。

在用户已明确选择的陈述范围内构造上下文：按主题聚合，对重复表述去重但保留
全部精确来源，把相反/被取代的旧陈述作为反例单独呈现（规范 §9.1，不只找支持
已有观点的证据）。用途与隐私沿用统一 Gate（profile.selected_claims / allows_purpose）
判定；这是确定性的证据边界呈现，不调用模型、不宣称语义理解。
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import personal_profile as profile

PIPELINE = "assistant-balanced-context-1"


def _statement(value: dict) -> str:
    text = value.get("text")
    return text if isinstance(text, str) else ""


async def balanced_context(
    db: AsyncSession, owner: str, *, claim_ids: list[str], purpose: str = "self"
) -> dict:
    """在选中范围内按主题构造去重的支持/反例平衡视图。"""
    # 逐条复用统一 Gate：用途、隐私、版本、依赖 active 都在 selected_claims 内判定。
    # 单条不满足（用途不允许/版本变化/依赖失效）只跳过该条，不拖垮整个上下文。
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
        # 按正文去重：同一表述只保留一个代表，但合并其全部精确来源。
        support_by_text: dict[str, dict] = {}
        for item in rows:
            text = _statement(item.value)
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

        # 反例：被本主题新陈述取代的旧版本，以及有效期已结束的历史表述。
        # 取代者是当前支持，被取代者才是反例；两者立场分离。
        text_by_id = {item.id: _statement(item.value) for item in rows}
        superseded_ids = {
            item.supersedes_id for item in rows
            if item.supersedes_id and item.supersedes_id in text_by_id
        }
        counter: dict[str, dict] = {}
        for item in rows:
            text = text_by_id[item.id]
            if not text:
                continue
            was_superseded = item.id in superseded_ids
            bounded_past = item.valid_to is not None
            if was_superseded or bounded_past:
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
        "pipeline": PIPELINE,
        "is_semantic_synthesis": False,
        "purpose": purpose,
        "note": "已选陈述的去重平衡视图；反例与支持分离，不代表语义综合。",
        "topics": topics,
    }
