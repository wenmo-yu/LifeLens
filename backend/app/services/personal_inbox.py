"""Lightweight aggregation of existing review queues; all actions stay in domain services."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_archive import ChatInsight
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.services import personal_source_review as source_review


async def page(db: AsyncSession, owner: str, offset: int, limit: int) -> dict:
    items: list[dict] = []
    insights = await db.scalars(
        select(ChatInsight)
        .where(
            ChatInsight.user_id == owner,
            ChatInsight.status.in_(("needs_review", "needs_revalidation")),
        )
        .order_by(ChatInsight.created_at.desc(), ChatInsight.id)
    )
    for row in insights:
        items.append(
            {
                "type": "chat_insight",
                "id": row.id,
                "revision": row.revision,
                "title": row.statement[:120],
                "reason": "证据变化，需重新核对"
                if row.status == "needs_revalidation"
                else "新认知待审核",
                "source": "chat-insight:" + row.id,
                "purpose": "self",
                "status": row.status,
                "action_url": "/insights",
                "created_at": row.created_at,
            }
        )
    claims = await db.execute(
        select(PersonalClaim, PersonalClaimVersion)
        .join(PersonalClaimVersion, PersonalClaimVersion.claim_id == PersonalClaim.id)
        .where(
            PersonalClaim.user_id == owner,
            PersonalClaim.deleted_at.is_(None),
            PersonalClaimVersion.known_to.is_(None),
            PersonalClaimVersion.approval_status == "proposed",
        )
    )
    for claim, version in claims:
        source_refs = list(version.source_refs or [])
        if any(str(ref).startswith("chat-insight:") for ref in source_refs):
            continue
        items.append(
            {
                "type": "profile_claim",
                "id": claim.id,
                "revision": claim.revision,
                "title": version.excerpt[:120],
                "reason": "档案候选待确认",
                "source": source_refs[0] if source_refs else "",
                "purpose": "self",
                "status": "proposed",
                "action_url": f"/profile?claim={claim.id}",
                "created_at": version.known_from,
            }
        )
    for entry in await source_review.pending_items(db, owner):
        items.append(
            {
                "type": "source_review",
                "id": str(entry["id"]),
                "revision": 1,
                "title": f"{entry['kind']} 来源待复核",
                "reason": "来源已变化或待确认",
                "source": "",
                "purpose": "self",
                "status": "pending",
                "action_url": "/profile",
                "created_at": None,
            }
        )
    items.sort(key=lambda item: (item["created_at"] is not None, item["created_at"]), reverse=True)
    total = len(items)
    window = items[offset : offset + limit]
    return {
        "total": total,
        "next_offset": offset + limit if offset + limit < total else None,
        "items": [
            {**item, "created_at": item["created_at"].isoformat() if item["created_at"] else None}
            for item in window
        ],
    }


async def counts(db: AsyncSession, owner: str) -> dict:
    result = await page(db, owner, 0, 1000)
    by_type: dict[str, int] = {}
    for item in result["items"]:
        by_type[item["type"]] = by_type.get(item["type"], 0) + 1
    return {"total": result["total"], "by_type": by_type}
