"""证据驱动访谈的追问候选（J3）。

追问来自未解决的认知状态：同一主题的相反/变化陈述（conflict）、证据时间过旧
（stale_evidence）、缺少精确来源（no_precise_source）、时间未知（time_unknown）。
每个候选绑定主题、当前认知版本、触发类型与精确证据引用（question_version 用
于统一引用协议），确定性离线生成，不调用模型、不宣称语义理解。
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_profile import PersonalClaim, PersonalClaimVersion

PIPELINE = "interview-candidates-local-1"
STALE_DAYS = 365

_TRIGGERS = {
    "conflict": "你现在更倾向哪种说法？能不能说清各自适用的时间或场景？",
    "no_precise_source": "能不能补一条能回看的具体记录，说明这个说法来自哪件事？",
    "time_unknown": "这件事大概发生在什么时候？方便的话给一个大致时间。",
    "stale_evidence": "之前提到的这个情况，现在还适用吗？",
}


def _statement(value: dict) -> str:
    text = value.get("text")
    return text if isinstance(text, str) else ""


async def question_candidates(
    db: AsyncSession, owner: str, *, limit: int = 20, offset: int = 0
) -> dict:
    """从已确认认知的未解决状态生成可追溯追问候选。"""
    rows = await db.execute(
        select(PersonalClaim, PersonalClaimVersion)
        .join(PersonalClaimVersion, PersonalClaimVersion.claim_id == PersonalClaim.id)
        .where(
            PersonalClaim.user_id == owner,
            PersonalClaim.deleted_at.is_(None),
            PersonalClaimVersion.approval_status == "confirmed",
        )
        .order_by(
            PersonalClaimVersion.subject_key,
            PersonalClaimVersion.known_from,
            PersonalClaimVersion.revision,
        )
    )
    by_topic: dict[str, list[tuple[PersonalClaim, PersonalClaimVersion]]] = {}
    for claim, version in rows.all():
        if version.user_id == owner:
            by_topic.setdefault(version.subject_key, []).append((claim, version))

    candidates: list[dict] = []
    now = datetime.now(UTC)
    stale_before = now - timedelta(days=STALE_DAYS)
    for topic, entries in sorted(by_topic.items()):
        triggers: set[str] = set()
        refs: list[str] = []
        statements: list[str] = []
        for _claim, version in entries:
            refs.extend(ref for ref in (version.source_refs or []) if isinstance(ref, str))
            text = _statement(version.value)
            if text:
                statements.append(text)
        if len(set(statements)) > 1:
            triggers.add("conflict")
        if not refs:
            triggers.add("no_precise_source")
        if all(version.date_precision == "unknown" and version.valid_from is None
               for _claim, version in entries):
            triggers.add("time_unknown")
        if all(
            (version.known_from.replace(tzinfo=UTC) if version.known_from.tzinfo is None
             else version.known_from.astimezone(UTC)) < stale_before
            for _claim, version in entries
        ):
            triggers.add("stale_evidence")
        if not triggers:
            continue
        revision = max(version.revision for _claim, version in entries)
        for trigger in sorted(triggers):
            candidates.append({
                "question_id": str(uuid4()),
                "question_version": 1,
                "pipeline": PIPELINE,
                "topic_key": topic,
                "trigger": trigger,
                "prompt": _TRIGGERS[trigger],
                "cognition_revision": revision,
                "evidence_refs": list(dict.fromkeys(refs)),
                "statements": list(dict.fromkeys(statements))[:5],
            })

    window = candidates[offset:offset + limit]
    return {
        "level": "local_aggregation",
        "pipeline": PIPELINE,
        "is_semantic_synthesis": False,
        "note": "确定性追问候选；跳过不等于否认，回答须经统一审核后形成新版本。",
        "total": len(candidates),
        "next_offset": offset + limit if offset + limit < len(candidates) else None,
        "candidates": window,
    }
