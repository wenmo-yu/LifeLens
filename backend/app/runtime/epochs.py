"""Data/restore epoch helpers (F8).

``data`` increments whenever an irreversible privacy/auth change happens
(source erasure/deletion, account deletion, token/task/grant revocation).
Backups record it; restore never lowers it and always bumps both ``data`` and
``restore`` so an old snapshot cannot silently rewind destructive history.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.runtime_epoch import RuntimeEpoch
from app.runtime.store import dialect_insert

DATA = "data"
RESTORE = "restore"


async def bump_epoch(session: AsyncSession, kind: str = DATA) -> int:
    now = datetime.now(UTC)
    await session.execute(
        dialect_insert(session, RuntimeEpoch)
        .values(kind=kind, value=0, updated_at=now)
        .on_conflict_do_nothing(index_elements=["kind"])
    )
    value = await session.scalar(
        update(RuntimeEpoch)
        .where(RuntimeEpoch.kind == kind)
        .values(value=RuntimeEpoch.value + 1, updated_at=now)
        .returning(RuntimeEpoch.value)
    )
    return int(value or 0)


async def read_epoch(session: AsyncSession, kind: str = DATA) -> int:
    value = await session.scalar(
        select(RuntimeEpoch.value).where(RuntimeEpoch.kind == kind)
    )
    return int(value or 0)
