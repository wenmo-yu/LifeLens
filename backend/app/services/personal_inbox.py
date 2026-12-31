"""Bounded aggregation of existing review queues; actions stay in domain services."""

from sqlalchemy import func, select

from app.models.personal_finding import PersonalFinding, PersonalFindingVersion
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.services import personal_source_review as source_review

_ACTIVE = ("needs_review", "needs_revalidation")
_ORDER = {"chat_insight": 0, "profile_claim": 1, "source_review": 2}


_KIND_LABELS = {"record": "个人记录", "goal": "目标", "decision": "决策", "career": "职业档案"}


def _key(item: dict) -> str:
    return f"{item['type']}:{item['id']}:{item['revision']}"


def _sort(item: dict):
    return (item["created_at"] is None, item["created_at"] or "", _ORDER[item["type"]], item["id"])


async def _insights(db, owner: str, offset: int, limit: int) -> tuple[int, list[dict]]:
    """The review queue reads authoritative Findings, not legacy insights."""
    base = select(PersonalFinding).where(
        PersonalFinding.user_id == owner, PersonalFinding.status.in_(_ACTIVE)
    )
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = (await db.scalars(
        base.order_by(PersonalFinding.updated_at.desc(), PersonalFinding.id)
        .offset(offset).limit(limit)
    )).all()
    result = []
    for row in rows:
        version = await db.scalar(
            select(PersonalFindingVersion).where(
                PersonalFindingVersion.finding_id == row.id,
                PersonalFindingVersion.revision == row.current_revision,
            )
        )
        result.append({
            "type": "chat_insight", "id": row.id, "revision": row.current_revision,
            "title": (version.statement if version else "")[:120],
            "reason": (
                "证据变化，需重新核对" if row.status == "needs_revalidation"
                else "新认知待确认"
            ),
            "source": f"finding:{row.id}", "purpose": "self", "status": row.status,
            "action_url": f"/insights?insight={row.id}", "created_at": row.updated_at,
        })
    return total, result


async def _claims(db, owner: str, offset: int, limit: int) -> tuple[int, list[dict]]:
    base = select(PersonalClaim, PersonalClaimVersion).join(
        PersonalClaimVersion, PersonalClaimVersion.claim_id == PersonalClaim.id
    ).where(
        PersonalClaim.user_id == owner,
        PersonalClaim.deleted_at.is_(None),
        PersonalClaimVersion.known_to.is_(None),
        PersonalClaimVersion.approval_status == "proposed",
    )
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = (await db.execute(
        base.order_by(PersonalClaimVersion.known_from.desc(), PersonalClaim.id)
        .offset(offset).limit(limit)
    )).all()
    result = []
    for claim, version in rows:
        refs = list(version.source_refs or [])
        if any(
            str(ref).startswith(("chat-insight:", "finding:"))
            for ref in refs
        ):
            continue
        result.append({
            "type": "profile_claim", "id": claim.id, "revision": claim.revision,
            "title": (version.context_excerpt or "")[:120], "reason": "档案候选待确认",
            "source": refs[0] if refs else "", "purpose": "self", "status": "proposed",
            "action_url": f"/profile?claim={claim.id}", "created_at": version.known_from,
        })
    return total, result


async def page(db, owner: str, offset: int, limit: int) -> dict:
    window = offset + limit
    total_i, insights = await _insights(db, owner, 0, window)
    total_c, claims = await _claims(db, owner, 0, window)
    sources = await source_review.pending_items(db, owner)
    entries = [{
        "type": "source_review", "id": str(item["id"]), "revision": 1,
        "title": f"{_KIND_LABELS.get(item['kind'], '资料')}来源待复核",
        "reason": "来源已变化或待确认",
        "source": str(item.get("source") or ""), "purpose": "self", "status": "pending",
        "action_url": str(item.get("action_url") or "/profile"),
        "created_at": None,
    } for item in sources]
    merged: dict[str, dict] = {}
    for item in [*insights, *claims, *entries]:
        merged.setdefault(_key(item), item)
    ordered = sorted(merged.values(), key=_sort, reverse=True)
    total = total_i + total_c + len(entries)
    return {
        "total": total,
        "next_offset": offset + limit if offset + limit < total else None,
        "items": [{
            **item,
            "created_at": item["created_at"].isoformat() if item["created_at"] else None,
        } for item in ordered[offset:offset + limit]],
    }


async def counts(db, owner: str) -> dict:
    insight_total = await db.scalar(
        select(func.count()).select_from(
            select(PersonalFinding.id).where(
                PersonalFinding.user_id == owner, PersonalFinding.status.in_(_ACTIVE)
            ).subquery()
        )
    ) or 0
    claim_total = await db.scalar(
        select(func.count()).select_from(
            select(PersonalClaim.id).join(
                PersonalClaimVersion, PersonalClaimVersion.claim_id == PersonalClaim.id
            ).where(
                PersonalClaim.user_id == owner,
                PersonalClaim.deleted_at.is_(None),
                PersonalClaimVersion.known_to.is_(None),
                PersonalClaimVersion.approval_status == "proposed",
            ).subquery()
        )
    ) or 0
    source_total = len(await source_review.pending_items(db, owner))
    return {
        "total": insight_total + claim_total + source_total,
        "by_type": {
            "chat_insight": insight_total,
            "profile_claim": claim_total,
            "source_review": source_total,
        },
    }
