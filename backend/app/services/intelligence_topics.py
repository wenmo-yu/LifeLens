"""跨来源主题时间线（J2）的确定性本地聚合。

把本人已确认、未撤回的权威陈述（含历史版本）按 subject_key 归为主题，
按观察时间排序，展示支持来源、被取代的旧陈述（反例/变化）、适用范围和
未知项。这里只做证据边界内的结构化呈现，不生成语义综合结论，明确标记
is_semantic_synthesis=False；真正的 L3 语义综合另由评测门禁约束。
"""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_profile import PersonalClaim, PersonalClaimVersion

PIPELINE = "topic-timeline-1"
CONFIRMED = "confirmed"
ACTIVE = "active"  # 当前版本：known_to 为空


def _utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.isoformat()


def _statement(value: dict) -> str:
    text = value.get("text")
    if isinstance(text, str):
        return text[:700]
    if value:
        first = next(iter(value.values()))
        if isinstance(first, str):
            return first[:700]
    return ""


def _unknowns(version: PersonalClaimVersion, superseded: bool) -> list[str]:
    result: list[str] = []
    if not version.source_refs:
        result.append("no_precise_source")
    if version.valid_from is None and version.date_precision == "unknown":
        result.append("time_unknown")
    if superseded:
        result.append("superseded_by_newer_statement")
    else:
        # 未给出结束时间时不宣称长期有效，当前适用性需用户核对。
        result.append("current_applicability_unknown")
    return result


async def topic_timeline(
    db: AsyncSession, owner: str, *, limit: int = 20, offset: int = 0
) -> dict:
    """按主题聚合权威陈述的时间线，返回证据边界内的结构化视图。"""
    versions = await db.execute(
        select(PersonalClaim, PersonalClaimVersion)
        .join(
            PersonalClaimVersion,
            PersonalClaimVersion.claim_id == PersonalClaim.id,
        )
        .where(
            PersonalClaim.user_id == owner,
            PersonalClaim.deleted_at.is_(None),
            PersonalClaimVersion.approval_status == CONFIRMED,
        )
        .order_by(
            PersonalClaimVersion.subject_key,
            PersonalClaimVersion.known_from,
            PersonalClaimVersion.revision,
        )
    )

    grouped: dict[str, list[dict]] = defaultdict(list)
    for claim, version in versions.all():
        if version.user_id != owner:
            continue
        is_current = version.known_to is None
        grouped[version.subject_key].append({
            "version": version,
            "claim": claim,
            "is_current": is_current,
        })

    all_keys = sorted(grouped)
    window = all_keys[offset:offset + limit]
    topics: list[dict] = []
    for key in window:
        rows = grouped[key]
        # 被任意新版本取代过的陈述记为反例/变化来源。
        superseded_ids = {
            row["version"].supersedes_id
            for row in rows if row["version"].supersedes_id
        }
        entries = []
        today = datetime.now(UTC).date()
        for row in rows:
            version: PersonalClaimVersion = row["version"]
            # 已被显式取代、历史版本或有效期已结束的陈述都视为历史状态。
            bounded_past = version.valid_to is not None and version.valid_to < today
            superseded = (
                version.claim_id in superseded_ids
                or not row["is_current"]
                or bounded_past
            )
            entries.append({
                "claim_id": version.claim_id,
                "revision": version.revision,
                "statement": _statement(version.value),
                "observed_at": _utc(version.valid_from and datetime.combine(
                    version.valid_from, datetime.min.time(), tzinfo=UTC
                )) or _utc(version.known_from),
                "known_at": _utc(version.known_from),
                "state": ACTIVE if row["is_current"] and not superseded else "superseded",
                "support": list(version.source_refs or []),
                "counter": [],
                "supersedes": version.supersedes_id,
                "scope": {
                    "valid_from": version.valid_from.isoformat() if version.valid_from else None,
                    "valid_to": version.valid_to.isoformat() if version.valid_to else None,
                    "date_precision": version.date_precision,
                },
                "unknowns": _unknowns(version, superseded),
            })
        # 时间顺序以观察时间为准，稳定追加 known_at/revision 打破并列。
        entries.sort(
            key=lambda item: (
                item["observed_at"] or "", item["known_at"] or "", item["revision"]
            )
        )
        # 更早的不同陈述作为变化/反例单独列出，立场分离而非拼成同一支持。
        # 既识别显式 supersedes 关系，也识别真实数据里"旧版本被 known_to 关闭"
        # 的时间变化；两者都不伪造当前适用性。
        for index, entry in enumerate(entries):
            if not entry["statement"]:
                continue
            for prior in entries[:index]:
                if not prior["statement"] or prior["statement"] == entry["statement"]:
                    continue
                explicit = entry["supersedes"] == prior["claim_id"]
                changed = prior["state"] == "superseded"
                if explicit or changed:
                    entry["counter"].append({
                        "claim_id": prior["claim_id"],
                        "revision": prior["revision"],
                        "statement": prior["statement"],
                    })
        topics.append({
            "topic_key": key,
            "entry_count": len(entries),
            "entries": entries,
        })

    next_offset = offset + limit if offset + limit < len(all_keys) else None
    return {
        "level": "local_aggregation",
        "pipeline": PIPELINE,
        "is_semantic_synthesis": False,
        "note": "证据边界内的确定性时间线；不代表语义综合或人格结论。",
        "total_topics": len(all_keys),
        "next_offset": next_offset,
        "topics": topics,
    }
