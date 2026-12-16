"""K29 compatibility facade for evidence-driven interview question candidates.

Delegates to the unified Finding authority (``interview_policy``); the old
route keeps its response aliases (``topic_key``, ``cognition_revision``) but
never reads the retired Claim-based heuristic on its own.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.intelligence import interview_policy

PIPELINE = interview_policy.PIPELINE
STALE_DAYS = interview_policy.STALE_DAYS


async def question_candidates(
    db: AsyncSession, owner: str, *, limit: int = 20, offset: int = 0
) -> dict:
    page = await interview_policy.question_candidates(
        db, owner, offset=offset, limit=limit,
    )
    candidates = [
        {
            **item,
            "topic_key": item["topic_id"],
            "cognition_revision": int(
                (item.get("binding") or {}).get("topic_revision") or 1
            ),
        }
        for item in page["candidates"]
    ]
    return {
        **page,
        "note": "确定性追问候选；跳过不等于否认，回答须经统一审核后形成新版本。",
        "candidates": candidates,
    }
