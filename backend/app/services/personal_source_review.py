"""Use adoption receipts as the authority for source correction and reconfirmation."""

import hashlib
import json

from sqlalchemy import select

from app.models.career_documents import CareerDossier
from app.models.personal_planning import PersonalDecision, PersonalDecisionModelTask, PersonalGoal
from app.models.personal_record import PersonalRecord
from app.runtime.store import check_write_scope

_KINDS = {"event": "record", "capacity_source": "record", "goal": "goal",
          "decision": "decision", "career": "career"}
_TYPES = {"record": PersonalRecord, "goal": PersonalGoal, "decision": PersonalDecision}


async def _pending(db, owner: str):
    tasks = await db.scalars(select(PersonalDecisionModelTask).where(
        PersonalDecisionModelTask.user_id == owner,
        PersonalDecisionModelTask.operation.in_(("interview_extract", "record_extract")),
    ))
    grouped = {}
    for task in tasks:
        for receipt in task.authorization.get("applied_targets", []):
            kind = _KINDS.get(receipt.get("kind"))
            if kind and receipt.get("source_status") == "stale":
                grouped.setdefault((kind, receipt["id"]), []).append((task, receipt))
    return grouped


def _token(refs: list) -> str:
    parts = sorted((task.id, item.get("source_item", ""), item.get("source_review_key", "legacy"))
                   for task, item in refs)
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


async def pending_ids(db, owner: str) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for kind, identifier in await _pending(db, owner):
        result.setdefault(kind, set()).add(identifier)
    return result


async def pending_items(db, owner: str) -> list[dict]:
    return [
        {"kind": kind, "id": identifier, "token": _token(refs),
         "interview_ids": sorted({task.decision_id for task, _ in refs})}
        for (kind, identifier), refs in (await _pending(db, owner)).items()
    ]


async def require_current(db, owner: str, kind: str, identifiers) -> None:
    if not identifiers:
        return
    pending = (await pending_ids(db, owner)).get(kind, ())
    if set(identifiers).intersection(pending):
        raise ValueError("选中的资料来源已变化，请先回到原条目重新核对")


async def pending_projection_ids(db, owner: str) -> set[str]:
    pending = (await pending_ids(db, owner)).get("career")
    if not pending:
        return set()
    dossier = await db.get(CareerDossier, owner)
    return {
        projection for entry in (dossier.entries if dossier else [])
        if entry["id"] in pending for projection in entry.get("projection_ids", [])
    }


async def confirm(db, owner: str, kind: str, identifier: str, token: str, revision: int) -> None:
    await check_write_scope(db, owner)
    refs = (await _pending(db, owner)).get((kind, identifier))
    if refs is None:
        raise LookupError("该条资料已复核或不存在")
    if kind == "career":
        dossier = await db.get(CareerDossier, owner, populate_existing=True)
        current = dossier.revision if dossier and any(
            entry.get("id") == identifier for entry in dossier.entries
        ) else None
    else:
        row = await db.get(_TYPES[kind], identifier, populate_existing=True)
        current = row.revision if row and row.user_id == owner and row.deleted_at is None else None
    if current != revision or _token(refs) != token:
        raise ValueError("资料或来源已变化，请重新读取后再确认")
    for task, receipt in refs:
        task.authorization = {
            **task.authorization, "applied_targets": [
                {**item, "source_status": "reconfirmed"} if item == receipt else item
                for item in task.authorization["applied_targets"]
            ],
        }
    await check_write_scope(db, owner, bump=True)
    await db.flush()
