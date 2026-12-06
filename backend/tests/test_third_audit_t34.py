"""Third audit T34: review period semantics and reporting basis."""

from datetime import date

import pytest

from app.schemas.personal_profile import ClaimDraft
from app.schemas.personal_week import WeekCapacity, WeekPlan, WeekPlannedAction
from app.services import personal_profile as profile
from app.services import personal_reflection as reflection
from app.services import personal_week as weeks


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


async def test_unlogged_ordinary_week_action_is_scheduled(session_factory):
    start = date(2026, 12, 7)
    async with session_factory.begin() as db:
        week = await weeks.set_capacity(db, "owner", start, WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", capacity_minutes=120, goal="本周练习",
        ))
        await weeks.save_plan(db, "owner", start, WeekPlan(
            revision=week.revision,
            actions=[WeekPlannedAction(title="尚未开始的普通周行动", planned_minutes=30)],
        ))
        snapshot = await reflection._snapshot(db, "owner", start, start, "Asia/Shanghai")
    assert snapshot["summary"]["scheduled_action_count"] == 1
    assert snapshot["summary"]["recorded_action_count"] == 0
    assert snapshot["summary"]["completed_action_count"] == 0
