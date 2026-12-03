"""Read tools for a request with an explicit personal source selection."""

from datetime import date
from uuid import UUID

from app.services import personal_planning as planning
from app.services import personal_record as records


async def get_personal_context(db, owner: str, args: dict, _context) -> dict:
    items = [
        await records.read_record(db, owner, str(UUID(identifier)))
        for identifier in args["record_ids"]
    ]
    return {"records": [item.model_dump(mode="json") for item in items]}


async def list_personal_goals(db, owner: str, args: dict, _context) -> dict:
    items = [
        await planning.read_goal(db, owner, str(UUID(identifier)))
        for identifier in args["goal_ids"]
    ]
    return {"goals": [item.model_dump(mode="json") for item in items]}


async def get_resource_ledger(db, owner: str, args: dict, _context) -> dict:
    week = date.fromisoformat(args["week"])
    if week.weekday() != 0:
        raise ValueError("请选择周一对应的周窗口")
    ledger = await planning.week_ledger_summary(db, owner, week)
    return {**ledger, "week_start": week.isoformat()}
