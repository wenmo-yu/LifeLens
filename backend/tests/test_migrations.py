import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import JSON, bindparam, create_engine, insert, inspect, select, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.database import Base
from app.migration_runner import run_migrations
from app.models.account_deletion import AccountDeletionReceipt
from app.models.agent import AgentMessage, AgentSession
from app.models.conversation import ConversationMessage, ConversationThread
from app.models.parsed_block import ParsedBlock
from app.models.run import AgentRun, RunEvent, RunScope
from app.models.source_document import SourceDocument
from app.runtime.backup import verify


def _head_revision() -> str:
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    return script.get_current_head()


def test_alembic_upgrade_creates_current_schema(tmp_path):
    database_path = tmp_path / "migration.db"
    async_url = f"sqlite+aiosqlite:///{database_path.as_posix()}"
    run_migrations(async_url)
    run_migrations(async_url)

    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    tables = set(inspect(engine).get_table_names())
    assert {
        "access_tokens",
        "account_deletion_receipts",
        "agent_runs",
        "agent_sessions",
        "agent_session_messages",
        "agent_runtime_slots",
        "agent_approvals",
        "agent_tool_ledger",
        "agent_artifacts",
        "agent_tasks",
        "agent_team_messages",
        "agent_task_budget_use",
        "agent_schedules",
        "agent_schedule_occurrences",
        "agent_roles",
        "agent_mcp_connectors",
        "agent_notification_reads",
        "agent_wake_reports",
        "runtime_heartbeats",
        "audit_events",
        "career_reports",
        "conversation_threads",
        "conversation_messages",
        "evaluation_runs",
        "evidence",
        "evidence_index_work",
        "deletion_work",
        "index_generations",
        "job_analyses",
        "parsed_blocks",
        "profile_items",
        "profile_update_proposals",
        "run_events",
        "run_scopes",
        "run_steps",
        "source_documents",
        # HY4-C/D
        "saved_jobs",
        "learning_progress",
        "assessment_results",
        "user_constraints",
        "dimension_definitions",
        "profile_extensions",
    } <= tables
    columns = {column["name"] for column in inspect(engine).get_columns("agent_mcp_connectors")}
    assert {"launch_command", "launch_cwd"} <= columns
    with engine.connect() as connection:
        revision = connection.scalar(text("select version_num from alembic_version"))
    assert revision == _head_revision()
    engine.dispose()


def test_migration_prunes_existing_agent_privacy_records(tmp_path):
    path = tmp_path / "legacy-privacy.db"
    url = f"sqlite+aiosqlite:///{path.as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "a4b5c6d7e8f9")
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    with engine.begin() as db:
        db.execute(insert(RunScope), [
            {"user_id": "removed", "key": "account_deleted", "generation": 1},
            {"user_id": "active", "key": "deletion", "generation": 1},
        ])
        db.execute(insert(AgentSession), [
            {"id": "removed", "user_id": "removed", "title": "private", "context_memory": None},
            {
                "id": "active", "user_id": "active", "title": "session",
                "context_memory": {"epoch": 1},
            },
        ])
        for key, epoch in (("old", 0), ("current", 1)):
            db.execute(insert(AgentRun).values(
                id=key, user_id="active", session_id="active", executor_kind="agent",
                operation="agent_chat", request_key=key, request_hash=key, input_epoch=epoch,
                status="succeeded", payload={"text": key}, result={"message": key},
            ))
            db.execute(insert(AgentMessage).values(
                id=key, run_id=key, session_id="active", user_id="active",
                role="assistant", content=key, message_seq=epoch + 1,
            ))
            db.execute(insert(RunEvent).values(
                run_id=key, seq=1, user_id="active", generation=1,
                event_type="message.delta", data={"text": key},
            ))
    run_migrations(url)
    with engine.connect() as db:
        assert db.scalars(select(AgentSession.id)).all() == ["active"]
        assert db.scalar(select(AgentSession.context_memory)) == {"epoch": 1}
        content = select(AgentMessage.content)
        assert db.scalar(content.where(AgentMessage.id == "current")) == "current"
        assert db.scalar(select(AgentMessage.content).where(AgentMessage.id == "old")) != "old"
        assert db.scalar(select(RunEvent.data).where(RunEvent.run_id == "old")) == {}
        assert db.scalar(select(RunEvent.data).where(RunEvent.run_id == "current")) == {
            "text": "current",
        }
    engine.dispose()


def test_desktop_migration_failure_restores_verified_snapshot(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    database = tmp_path / "profile.db"
    url = f"sqlite+aiosqlite:///{database.as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    previous = "d2e3f4a5b6c7"
    command.upgrade(config, previous)

    def fail_after_partial_change(_config, _target):
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("CREATE TABLE incomplete_upgrade (id INTEGER)")
            connection.commit()
        raise RuntimeError("simulated migration failure")

    monkeypatch.setattr(command, "upgrade", fail_after_partial_change)
    with pytest.raises(RuntimeError, match="restored"):
        run_migrations(url, backup_before_upgrade=True)
    assert verify(database)["revision"] == previous
    with closing(sqlite3.connect(database)) as connection:
        assert not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'incomplete_upgrade'"
        ).fetchone()


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
def test_previous_revision_upgrades_live_records(tmp_path, dialect):
    database_name = None
    base_url = None
    if dialect == "postgresql":
        base_url = os.getenv("LIFELENS_TEST_POSTGRES_URL")
        if not base_url:
            pytest.skip("Set LIFELENS_TEST_POSTGRES_URL to an empty test database")
        database_name = f"mig_{uuid4().hex[:12]}"
        asyncio.run(_pg_admin(base_url, f'CREATE DATABASE "{database_name}"'))
        url = make_url(base_url).set(database=database_name).render_as_string(
            hide_password=False
        )
    else:
        url = f"sqlite+aiosqlite:///{(tmp_path / 'previous.db').as_posix()}"
    try:
        _run_previous_revision_case(tmp_path, dialect, url)
    finally:
        if database_name is not None:
            asyncio.run(_pg_admin(
                base_url, f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'
            ))


async def _pg_admin(base_url: str, statement: str) -> None:
    admin_url = make_url(base_url).set(database="postgres")
    engine = create_async_engine(admin_url)
    try:
        async with engine.connect() as conn:
            await conn.execution_options(isolation_level="AUTOCOMMIT")
            await conn.execute(text(statement))
    finally:
        await engine.dispose()


def _run_previous_revision_case(tmp_path, dialect, url):
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "d0e1f2a3b4c5")
    token_id, run_id, audit_id = (str(uuid4()) for _ in range(3))

    async def seed() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("""INSERT INTO access_tokens
                    (id, user_id, name, token_hash, scopes, active)
                    VALUES (:token, 'migration-owner', 'owner', :digest, '["manage"]', true)
                    """), {"token": token_id, "digest": "a" * 64})
                await conn.execute(text("""INSERT INTO agent_runs
                    (id, user_id, operation, request_key, request_hash, status, payload,
                     confirmation, input_epoch, attempts, max_attempts, fencing_token, event_seq)
                    VALUES (:run, 'migration-owner', 'job_analysis', 'key', :digest,
                            'running', '{}', 'approved', 0, 1, 3, 2, 0)
                    """), {"run": run_id, "digest": "b" * 64})
                insert_audit = text("""INSERT INTO audit_events
                    (id, user_id, action, resource_type, details)
                    VALUES (:audit, 'migration-owner', 'mcp.evidence.search', 'evidence', :details)
                    """).bindparams(bindparam("details", type_=JSON))
                await conn.execute(insert_audit, {
                    "audit": audit_id,
                    "details": {"count": 2, "query": "synthetic-private-search-marker"},
                })
        finally:
            await engine.dispose()

    async def validate() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:
                assert await conn.scalar(text("select version_num from alembic_version")) == (
                    _head_revision()
                )
                token = (await conn.execute(text(
                    "select audience, resource, expires_at from access_tokens where id=:id"
                ), {"id": token_id})).one()
                assert token[:2] == ("api", None)
                expires = token.expires_at
                if isinstance(expires, str):
                    expires = datetime.fromisoformat(expires)
                assert datetime.now(UTC) < expires.replace(tzinfo=UTC) <= (
                    datetime.now(UTC) + timedelta(days=7)
                )
                run = (await conn.execute(text(
                    "select status, fencing_token, event_seq from agent_runs where id=:id"
                ), {"id": run_id})).one()
                assert tuple(run) == ("interrupted", 3, 1)
                details = await conn.scalar(text(
                    "select details from audit_events where id=:id"
                ), {"id": audit_id})
                assert "synthetic-private-search-marker" not in str(details)
                assert "count" in str(details)
        finally:
            await engine.dispose()

    asyncio.run(seed())
    run_migrations(url, backup_before_upgrade=dialect == "sqlite")
    if dialect == "sqlite":
        backups = list((tmp_path / "backups").glob("*.db"))
        assert len(backups) == 1
        assert verify(backups[0])["revision"] == "d0e1f2a3b4c5"
    asyncio.run(validate())


def test_migration_runner_adopts_legacy_create_all_database(tmp_path):
    database_path = tmp_path / "legacy.db"
    async_url = f"sqlite+aiosqlite:///{database_path.as_posix()}"

    async def create_legacy_schema() -> None:
        engine = create_async_engine(async_url)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await connection.run_sync(ConversationThread.__table__.drop)
            await connection.run_sync(ConversationMessage.__table__.drop)
            await connection.run_sync(AccountDeletionReceipt.__table__.drop)
            await connection.run_sync(ParsedBlock.__table__.drop)
            await connection.run_sync(SourceDocument.__table__.drop)
        await engine.dispose()

    asyncio.run(create_legacy_schema())
    run_migrations(async_url)

    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with engine.connect() as connection:
        revision = connection.scalar(text("select version_num from alembic_version"))
    assert revision == _head_revision()
    assert "conversation_threads" in inspect(engine).get_table_names()
    assert "account_deletion_receipts" in inspect(engine).get_table_names()
    engine.dispose()
