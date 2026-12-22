"""Round-36 D10/H13：崩溃后租约恢复与备份恢复失败保护。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.intelligence_job import IntelligenceAttempt, IntelligenceJob, IntelligenceUnit
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.runtime.backup import backup, main, verify
from app.services.intelligence import analysis, worker
from app.services.intelligence import source_refs as refs

OWNER = "round36-crash"


def _stable_model_target(monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def scope():
        with monkeypatch.context() as env:
            env.setenv("AI_PROVIDER", "local")
            env.setenv("AI_BASE_URL", "http://127.0.0.1:9/v1")
            env.setenv("AI_MODEL", "m36-crash-model")
            get_settings.cache_clear()
            yield
        get_settings.cache_clear()

    return scope()


async def _leased_job(db, *, dispatch_state: str):
    text = "崩溃恢复场景的合成原文，用于验证租约与计费终态。"
    record_id = str(uuid4())
    db.add(PersonalRecord(
        id=record_id, user_id=OWNER, request_key=str(uuid4()),
        recorded_at=datetime.now(UTC), revision=1,
    ))
    db.add(PersonalRecordVersion(
        record_id=record_id, revision=1, body=text,
        event_date=date(2026, 10, 12), source_note="self_note",
    ))
    await db.flush()
    ref = {
        "kind": "record", "source_id": record_id, "source_version": "1",
        "span_start": 0, "span_end": len(text),
        "span_hash": refs.span_hash(text, 0, len(text)),
        "subject": "self", "role": "support",
        "category": "preference", "modality": "assertion",
        "input_id": "m01",
    }
    target = {
        "provider": "local", "model": "m36-crash-model",
        "endpoint": "http://127.0.0.1:9/v1/chat/completions",
        "max_output_tokens": 512,
    }
    preview = await analysis.preview(
        db, OWNER, refs=[ref], level="L1", target=target, budget=4000,
    )
    job = await analysis.authorize(
        db, OWNER, request_key=str(uuid4()), preview_data=preview,
    )
    unit = await db.scalar(
        select(IntelligenceUnit).where(IntelligenceUnit.job_id == job["id"])
    )
    assert unit is not None and unit.attempt_no == 0
    lease_id = str(uuid4())
    # Simulate a worker that died while holding lease #1; no attempt exists yet
    # because authorize only queues the unit.
    unit.attempt_no = 1
    unit.status = "leased"
    unit.lease_id = lease_id
    unit.lease_until = datetime.now(UTC) - timedelta(seconds=5)
    attempt = IntelligenceAttempt(
        id=str(uuid4()), job_id=job["id"], unit_id=unit.id,
        attempt_no=1, user_id=OWNER, lease_id=lease_id,
        payload_hash="h" * 64, target_fingerprint=job["fingerprint"],
        reserved_tokens=200, billing_state="held", dispatch_state=dispatch_state,
        started_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    db.add(attempt)
    await db.commit()
    return job, unit, attempt


@pytest.mark.asyncio
async def test_d10_sent_lease_expiry_becomes_unknown_without_free_retry(
    session_factory, monkeypatch,
):
    """A worker that died after dispatch must not turn a sent call into a free retry."""
    with _stable_model_target(monkeypatch):
        await _sent_lease_case(session_factory)


async def _sent_lease_case(session_factory):
    async with session_factory() as db:
        job, unit, attempt = await _leased_job(db, dispatch_state="sent")

        claim = await worker._claim(db)
        await db.commit()
        assert claim is None, "unknown-outcome unit must not be re-claimed"

        recovered = await db.get(IntelligenceUnit, unit.id, populate_existing=True)
        assert recovered.status == "unknown"
        assert recovered.lease_id is None and recovered.lease_until is None
        refreshed = await db.get(IntelligenceAttempt, attempt.id, populate_existing=True)
        assert refreshed.billing_state == "unknown"
        assert refreshed.dispatch_state == "unknown_result"
        assert refreshed.error_code == "lease_expired_unknown"
        assert refreshed.finished_at is not None
        parent = await db.get(IntelligenceJob, job["id"], populate_existing=True)
        assert parent.execution_state != "running"


@pytest.mark.asyncio
async def test_d10_unsent_lease_expiry_returns_to_queue_once(
    session_factory, monkeypatch,
):
    """A worker that died before transport may hand the unit back to the queue."""
    with _stable_model_target(monkeypatch):
        await _unsent_lease_case(session_factory)


async def _unsent_lease_case(session_factory):
    async with session_factory() as db:
        _, unit, attempt = await _leased_job(db, dispatch_state="queued")

        claim = await worker._claim(db)
        await db.commit()
        assert claim is not None, "unsent claim must return to the queue"
        assert claim["unit_id"] == unit.id
        reclaimed = await db.get(IntelligenceUnit, unit.id, populate_existing=True)
        assert reclaimed.attempt_no == 2
        cancelled = await db.get(IntelligenceAttempt, attempt.id, populate_existing=True)
        assert cancelled.billing_state == "cancelled"
        assert cancelled.dispatch_state == "expired"
        assert cancelled.error_code == "lease_expired"


def _make_source(path):
    connection = sqlite3.connect(path)
    connection.execute("create table alembic_version (version_num text)")
    connection.execute("insert into alembic_version values ('9b2c3d4e5f6a')")
    connection.execute("create table personal_records (id text, body text)")
    connection.execute("insert into personal_records values ('r1', 'current body')")
    connection.commit()
    connection.close()


def test_h13_corrupt_snapshot_restore_refuses_without_touching_target(tmp_path):
    source = tmp_path / "workspace.db"
    _make_source(source)

    snapshot = backup(f"sqlite+aiosqlite:///{source.as_posix()}", tmp_path / "backups")
    with snapshot.open("r+b") as stream:
        stream.seek(64)
        stream.write(b"\x00" * 512)
    assert verify(snapshot)["ok"] is False

    url = f"sqlite+aiosqlite:///{source.as_posix()}"
    assert main(["--verify", str(snapshot)]) == 1
    assert main(["--restore", str(snapshot), "--database-url", url]) == 2
    connection = sqlite3.connect(source)
    assert connection.execute("select body from personal_records").fetchall() == [("current body",)]
    connection.close()


def test_h13_schema_mismatch_restore_refuses_without_touching_target(tmp_path):
    source = tmp_path / "workspace.db"
    _make_source(source)

    snapshot = backup(f"sqlite+aiosqlite:///{source.as_posix()}", tmp_path / "backups")
    with sqlite3.connect(snapshot) as connection:
        connection.execute("update alembic_version set version_num = '000000000000'")
        connection.commit()

    url = f"sqlite+aiosqlite:///{source.as_posix()}"
    assert main(["--restore", str(snapshot), "--database-url", url]) == 2
    connection = sqlite3.connect(source)
    assert connection.execute("select body from personal_records").fetchall() == [("current body",)]
    cursor = connection.execute("select version_num from alembic_version")
    assert cursor.fetchone()[0] == "9b2c3d4e5f6a"
    connection.close()
