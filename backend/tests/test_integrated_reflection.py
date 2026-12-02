"""第一轮整体整改 T05：复盘统计从权威日志出发。"""

from datetime import date, timedelta
from uuid import uuid4

from app.models.personal_planning import PersonalPlan
from app.services import personal_reflection as reflection


def _plan(user_id, week, revision=1, status="draft"):
    return PersonalPlan(
        id=str(uuid4()),
        user_id=user_id,
        request_key=str(uuid4()),
        logical_key=str(uuid4()),
        week_start=week,
        revision=revision,
        status=status,
        goal_ids=[],
        actions=[],
        input_revision_set={},
        feasibility="feasible",
        created_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
    )


async def test_r46_snapshot_includes_plans_beyond_first_50(session_factory):
    """R46/B15：复盘不能先截最近 50 计划再过滤。"""
    owner = "reflection-remediation-owner"
    start = date(2024, 1, 1)
    end = date(2025, 12, 31)
    async with session_factory() as db:
        # 61 个计划：最早一个在 2024，其余 60 个在 2025 之后但超出 end 窗口。
        db.add(_plan(owner, start))
        for index in range(60):
            db.add(_plan(owner, date(2026, 1, 5) + timedelta(weeks=index)))
        await db.commit()

    async with session_factory() as db:
        snapshot = await reflection._snapshot(db, owner, start, end)
    assert snapshot["summary"]["plan_count"] == 1, "跨年窗口内最早的计划不能被 50 条上限截断"
