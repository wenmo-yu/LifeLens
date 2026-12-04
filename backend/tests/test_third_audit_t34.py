"""Third audit T34: review period semantics and reporting basis."""

from datetime import date

import pytest

from app.schemas.personal_profile import ClaimDraft
from app.services import personal_profile as profile
from app.services import personal_reflection as reflection


def claim(text, **fields):
    payload = {
        "subject_key": "reflection.note", "kind": "reflection",
        "value": {"text": text}, "source_refs": ["manual:profile"],
        "privacy_scope": "personal",
    }
    payload.update(fields)
    return ClaimDraft(**payload)


@pytest.mark.asyncio
async def test_past_review_does_not_include_future_claim(session_factory):
    """Z22: a claim effective only in 2026 must not appear in a 2025 review."""
    async with session_factory.begin() as db:
        future = await profile.create_claim(db, "owner", claim(
            "2026 才生效的偏好", valid_from=date(2026, 1, 1),
        ), approved=True)
        await db.flush()

        snapshot = await reflection._snapshot(
            db, "owner", date(2025, 1, 1), date(2025, 12, 31), "Asia/Shanghai",
        )
        assert future.id not in {item["id"] for item in snapshot["claims"]}
