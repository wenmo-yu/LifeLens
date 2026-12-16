"""K29 compatibility facade for the cross-source topic timeline.

Delegates to the unified Finding/TopicMembership timeline in
``app.services.intelligence.topics``; no parallel Claim-based grouping remains.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.intelligence import topics as unified

PIPELINE = unified.PIPELINE


async def topic_timeline(
    db: AsyncSession, owner: str, *, limit: int = 20, offset: int = 0
) -> dict:
    page = await unified.topic_timeline(db, owner, limit=limit, offset=offset)
    return {
        **page,
        "note": "证据边界内的确定性时间线；旧路由委托统一主题权威，不代表语义综合。",
    }
