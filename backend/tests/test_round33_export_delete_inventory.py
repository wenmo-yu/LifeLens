"""Round-33 M30：新旧全副本导出/删除清单与删除后在途栅栏。"""

from __future__ import annotations

import importlib
import pkgutil
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, Float, Integer, func, select

from app.core.database import Base
from app.models.run import AgentRun, EvidenceIndexWork
from app.runtime import store
from app.schemas.personal_record import RecordInput
from app.security.auth import DELETED_ACCOUNT, Principal
from app.services import personal_record as records
from app.services import privacy

pytestmark = pytest.mark.asyncio


def _load_all_models() -> None:
    import app.models

    for module in pkgutil.iter_modules(app.models.__path__):
        if not module.name.startswith("_"):
            importlib.import_module(f"app.models.{module.name}")


def _owner_tables() -> list:
    _load_all_models()
    tables = []
    for table in Base.metadata.sorted_tables:
        columns = {column.name for column in table.columns}
        if columns & {"user_id", "owner_id"}:
            tables.append(table)
    return tables


_ENUM_VALUES = {
    ("agent_approvals", "status"): "pending",
    ("agent_mcp_connectors", "state"): "registered",
    ("agent_roles", "state"): "active",
    ("agent_runs", "status"): "queued",
    ("agent_runs", "executor_kind"): "workflow",
    ("agent_schedule_occurrences", "status"): "pending",
    ("agent_schedules", "state"): "active",
    ("agent_schedules", "misfire_policy"): "skip",
    ("agent_session_messages", "role"): "user",
    ("agent_sessions", "status"): "active",
    ("agent_tasks", "status"): "queued",
    ("agent_tool_ledger", "status"): "pending",
    ("finding_citations", "span_start"): 0,
    ("finding_citations", "span_end"): 1,
    ("personal_claims", "kind"): "preference",
    ("personal_claims", "privacy_scope"): "personal",
    ("personal_claim_versions", "date_precision"): "unknown",
    ("personal_claim_versions", "approval_status"): "confirmed",
    ("personal_claim_versions", "subject_key"): "preferences.learning_method",
    ("personal_claims", "subject_key"): "preferences.learning_method",
    ("personal_claim_versions", "context_excerpt"): "合成摘录",
}


def _value(table_name: str, column, index: int):
    name = column.name
    if (table_name, name) in _ENUM_VALUES:
        return _ENUM_VALUES[(table_name, name)]
    if name in {"user_id", "owner_id"}:
        return None  # replaced with owner
    typ = column.type
    if isinstance(typ, JSON):
        if name in {
            "source_refs", "goal_ids", "actions", "options", "criteria",
            "filenames", "participants", "history", "questions",
        }:
            return []
        if name == "value":
            return {"text": "合成值"}
        return {}
    if isinstance(typ, DateTime):
        return datetime.now(UTC)
    if isinstance(typ, Date):
        return date(2026, 12, 14)
    if isinstance(typ, Boolean):
        return False
    if isinstance(typ, (Integer, BigInteger)):
        return 1 if column.primary_key else 0
    if isinstance(typ, Float):
        return 0.0
    text = f"m30-{name}-{index}"
    length = getattr(typ, "length", None)
    return text[:length] if length else text


def _row_ids(tables: list) -> dict[str, str]:
    ids: dict[str, str] = {}
    for index, table in enumerate(tables):
        if "id" in table.c and table.c.id.primary_key:
            ids[table.name] = f"m30-{index}-{table.name}"[:36]
    return ids


def _synthetic_row(table, owner: str, index: int, ids: dict[str, str]) -> dict:
    row: dict = {}
    for column in table.columns:
        if column.name in {"user_id", "owner_id"}:
            row[column.name] = owner
            continue
        if column.name == "id" and column.primary_key and table.name in ids:
            row["id"] = ids[table.name]
            continue
        if table.name == "personal_claim_versions" and column.name == "claim_id":
            row[column.name] = ids["personal_claims"]
            continue
        if table.name == "personal_import_messages" and column.name == "batch_id":
            row[column.name] = ids["personal_import_batches"]
            continue
        if table.name == "personal_import_message_sources" and column.name == "message_id":
            row[column.name] = ids["personal_import_messages"]
            continue
        if table.name == "personal_import_message_sources" and column.name == "batch_id":
            row[column.name] = ids["personal_import_batches"]
            continue
        if column.primary_key or (not column.nullable and column.default is None):
            row[column.name] = _value(table.name, column, index)
    return row


async def _count(db, table, owner: str) -> int:
    column = table.c.user_id if "user_id" in table.c else table.c.owner_id
    return int(await db.scalar(
        select(func.count()).select_from(table).where(column == owner)
    ) or 0)


async def test_m30_export_and_delete_cover_all_user_owned_tables(session_factory):
    owner = f"round33-owner-{uuid4().hex[:8]}"
    tables = _owner_tables()
    assert len(tables) >= 80
    ids = _row_ids(tables)
    async with session_factory() as db:
        for index, table in enumerate(tables):
            await db.execute(table.insert().values(**_synthetic_row(table, owner, index, ids)))
        await db.commit()

        exported = await privacy.export_user_data(db, principal=Principal(owner, None, ("*",)))
        assert exported["user_id"] == owner
        for section in (
            "personal_record_history", "personal_weeks", "personal_calendar_rules",
            "personal_profile", "intelligence", "personal_planning",
            "personal_interviews", "personal_reflection", "chat_archive",
        ):
            assert section in exported, section
        assert exported["personal_planning"]
        assert exported["personal_reflection"]
        assert exported["intelligence"]["jobs"]

        seeded = {table.name: await _count(db, table, owner) for table in tables}
        assert all(count >= 1 for count in seeded.values()), seeded

        receipt = await privacy.delete_user_account(
            db, principal=Principal(owner, None, ("*",)),
        )
        assert receipt["deleted_counts"]

        leftovers = {}
        for table in tables:
            remaining = await _count(db, table, owner)
            if remaining:
                leftovers[table.name] = remaining
        # RunScope keeps only the deletion fences (input/deletion/deleted_account)
        # as tombstones; evidence_index_work keeps only body-free delete work.
        assert set(leftovers) <= {"run_scopes", "evidence_index_work"}, leftovers
        run_scopes = await db.execute(
            select(store.RunScope.key, store.RunScope.generation).where(
                store.RunScope.user_id == owner
            )
        )
        keys = dict(run_scopes.all())
        assert keys.get(DELETED_ACCOUNT, 0) >= 1
        assert set(keys) <= {store.INPUT, store.DELETION, DELETED_ACCOUNT}
        if "evidence_index_work" in leftovers:
            rows = await db.execute(
                select(EvidenceIndexWork.action).where(
                    EvidenceIndexWork.user_id == owner
                )
            )
            assert set(rows.scalars().all()) == {"delete"}
        for table in tables:
            if table.name in {"run_scopes", "evidence_index_work"}:
                continue
            assert await _count(db, table, owner) == 0, table.name


async def test_m30_deleted_account_fences_inflight_work_and_old_tokens(session_factory):
    owner = f"round33-fence-{uuid4().hex[:8]}"
    async with session_factory() as db:
        await records.create_record(
            db, owner, str(uuid4()), RecordInput(body="合成在途写入原稿。"),
        )
        await db.commit()
        await privacy.delete_user_account(
            db, principal=Principal(owner, None, ("*",)),
        )
        with pytest.raises(store.StaleInput, match="deleted"):
            await store.check_write_scope(db, owner)
        stale_run = AgentRun(
            id=str(uuid4()), user_id=owner, operation="record_extract",
            request_key=str(uuid4()), request_hash="h" * 64, input_epoch=0,
        )
        with pytest.raises(store.StaleInput):
            await store.check_inputs(db, stale_run)
        with pytest.raises(store.StaleInput, match="deleted"):
            await records.create_record(
                db, owner, str(uuid4()), RecordInput(body="删除后的迟到写回。"),
            )
        from app.security.auth import load_run_token

        assert await load_run_token(db, str(uuid4()), owner) is None
