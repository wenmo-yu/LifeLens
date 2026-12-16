"""K29 compatibility facade for the balanced personal-assistant context.

The implementation lives in ``app.services.intelligence.context``; this module
only delegates so old routes cannot accumulate a second reading authority.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.intelligence.context import balanced_context as _balanced


async def balanced_context(
    db: AsyncSession, owner: str, *, claim_ids: list[str], purpose: str = "self"
) -> dict:
    return await _balanced(db, owner, claim_ids=claim_ids, purpose=purpose)
