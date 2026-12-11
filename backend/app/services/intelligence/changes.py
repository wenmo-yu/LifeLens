"""M2 change feed: observable cognition changes, not a model-generated story."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.intelligence_job import IntelligenceCoverage
from app.models.personal_finding import (
    FindingEffect,
    PersonalFinding,
    PersonalFindingVersion,
)

PIPELINE = "intelligence-change-feed-1"


def _utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.isoformat()


async def change_feed(
    db: AsyncSession, owner: str, *, offset: int = 0, limit: int = 20
) -> dict:
    """Summarise new, revised, pending and invalidated Finding changes."""

    rows = await db.execute(
        select(PersonalFinding, PersonalFindingVersion)
        .join(
            PersonalFindingVersion,
            PersonalFindingVersion.finding_id == PersonalFinding.id,
        )
        .where(PersonalFinding.user_id == owner, PersonalFindingVersion.user_id == owner)
        .order_by(PersonalFindingVersion.known_from.desc(), PersonalFinding.id)
    )
    effects = await db.scalars(
        select(func.count()).select_from(FindingEffect).where(
            FindingEffect.user_id == owner
        )
    )
    success = await db.scalars(
        select(func.count()).select_from(IntelligenceCoverage).where(
            IntelligenceCoverage.user_id == owner,
            IntelligenceCoverage.state == "success",
        )
    )
    stale = await db.scalars(
        select(func.count()).select_from(IntelligenceCoverage).where(
            IntelligenceCoverage.user_id == owner,
            IntelligenceCoverage.state != "success",
        )
    )
    items = []
    for finding, version in rows.all():
        if finding.status in ("rejected", "withdrawn"):
            kind = "invalidated"
        elif version.known_to is not None:
            kind = "revised"
        elif finding.status == "confirmed":
            kind = "confirmed"
        elif finding.status == "needs_revalidation":
            kind = "needs_revalidation"
        else:
            kind = "new"
        items.append({
            "finding_id": finding.id,
            "revision": version.revision,
            "kind": kind,
            "statement": version.statement,
            "status": finding.status,
            "topic_id": version.topic_id,
            "changed_at": _utc(version.known_from),
            "claim_id": finding.claim_id,
        })
    window = items[offset:offset + limit]
    return {
        "level": "local_aggregation",
        "pipeline": PIPELINE,
        "is_semantic_synthesis": False,
        "total": len(items),
        "next_offset": offset + limit if offset + limit < len(items) else None,
        "coverage": {
            "success": int(success or 0), "stale": int(stale or 0),
            "effects": int(effects or 0),
        },
        "items": window,
    }
