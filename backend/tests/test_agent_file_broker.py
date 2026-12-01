"""M5 workspace file broker policy and idempotent writes."""

import hashlib
import os
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.config import WorkspaceGrant
from app.models.agent import AgentApproval, AgentSession, AgentToolLedger
from app.models.run import AgentRun
from app.runtime import store as workflow
from app.runtime.agent import file_broker, tools
from app.runtime.agent.privacy import redact_old_evidence


def configure(monkeypatch, root, *, extensions=".txt,.md", max_bytes=1024):
    monkeypatch.setattr(
        file_broker,
        "get_settings",
        lambda: SimpleNamespace(
            agent_workspace_root=str(root),
            agent_workspace_grants=[
                WorkspaceGrant(user_id="u1", workspace_id="default", directory=".", write=True),
            ],
            agent_file_allow_extensions=extensions,
            agent_file_max_bytes=max_bytes,
        ),
    )


@pytest_asyncio.fixture(autouse=True)
async def workspace_session(session_factory):
    async with session_factory.begin() as session:
        session.add(AgentSession(id="s1", user_id="u1", workspace_id="default", title="Files"))


async def _approval(session, *, args, user="u1", run="r1", invocation="call-1", status="approved"):
    record = AgentApproval(
        run_id=run,
        user_id=user,
        session_id="s1",
        invocation_id=invocation,
        tool="write_workspace_file",
        args_digest=tools.digest_args(args),
        scope="workspace.write",
        status=status,
    )
    session.add(record)
    await session.flush()
    return record


async def _invoke(session, *, args, approval, fence=1, reauthorize=None):
    async def check_session():
        assert await session.get(AgentSession, "s1") is not None

    return await tools.invoke(
        session,
        user_id="u1",
        name="write_workspace_file",
        args=args,
        run_id="r1",
        session_id="s1",
        invocation_id=approval.invocation_id,
        approval_id=approval.id,
        approved=approval.status == "approved",
        args_digest=tools.digest_args(args),
        actor_token_id="test-actor",
        fencing_token=fence,
        reauthorize=reauthorize or check_session,
    )


async def test_read_file_accepts_clean_relative_path(session_factory, tmp_path, monkeypatch):
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.txt").write_text("证据内容", encoding="utf-8")
    configure(monkeypatch, tmp_path)
    async with session_factory.begin() as session:
        result = await tools.invoke(
            session, user_id="u1", name="read_workspace_file",
            args={"path": "notes/a.txt"}, run_id="r1",
            session_id="s1", actor_token_id="test-actor",
        )
    assert result == {
        "path": "notes/a.txt", "content": "证据内容", "bytes": 12,
        "version": hashlib.sha256("证据内容".encode()).hexdigest(),
    }


@pytest.mark.parametrize(
    "path,code",
    [
        ("../secret.txt", "path_denied"),
        ("/etc/passwd", "path_denied"),
        ("C:/Windows/win.ini", "path_denied"),
        ("//server/share/file.txt", "path_denied"),
        ("notes/a.txt:stream", "path_denied"),
        ("notes\\a.txt", "path_denied"),
        ("notes/./a.txt", "path_denied"),
        ("notes/a.exe", "extension_denied"),
        ("missing.txt", "file_not_found"),
    ],
)
async def test_read_file_denies_unsafe_paths(
    session_factory, tmp_path, monkeypatch, path, code
):
    configure(monkeypatch, tmp_path)
    async with session_factory.begin() as session:
        with pytest.raises(tools.ToolRejected) as exc:
            await tools.invoke(
                session, user_id="u1", name="read_workspace_file",
                args={"path": path}, run_id="r1",
                session_id="s1", actor_token_id="test-actor",
            )
    assert exc.value.code == code


async def test_read_file_denies_symlink_escape(session_factory, tmp_path, monkeypatch):
    outside = tmp_path.parent / "outside-secret.txt"
    outside.write_text("secret", encoding="utf-8")
    try:
        (tmp_path / "link.txt").symlink_to(outside)
    except OSError as exc:
        outside.unlink(missing_ok=True)
        pytest.skip(f"symlink creation is not available on this host: {exc}")
    configure(monkeypatch, tmp_path)
    async with session_factory.begin() as session:
        with pytest.raises(tools.ToolRejected) as exc:
            await tools.invoke(
                session, user_id="u1", name="read_workspace_file",
                args={"path": "link.txt"}, run_id="r1",
                session_id="s1", actor_token_id="test-actor",
            )
    assert exc.value.code == "path_denied"
    outside.unlink(missing_ok=True)


async def test_read_file_denies_oversized_file(session_factory, tmp_path, monkeypatch):
    (tmp_path / "big.txt").write_text("x" * 2000, encoding="utf-8")
    configure(monkeypatch, tmp_path, max_bytes=1024)
    async with session_factory.begin() as session:
        with pytest.raises(tools.ToolRejected) as exc:
            await tools.invoke(
                session, user_id="u1", name="read_workspace_file",
                args={"path": "big.txt"}, run_id="r1",
                session_id="s1", actor_token_id="test-actor",
            )
    assert exc.value.code == "file_too_large"


async def test_write_file_requires_approval_and_is_idempotent(
    session_factory, tmp_path, monkeypatch
):
    configure(monkeypatch, tmp_path)
    args = {"path": "notes/a.md", "content": "第一条", "expected_version": None}
    async with session_factory() as session:
        with pytest.raises(tools.ToolRejected) as missing:
            await tools.invoke(
                session, user_id="u1", name="write_workspace_file",
                args=args, run_id="r1", invocation_id="call-1",
            )
        assert missing.value.code == "approval_required"
        approval = await _approval(session, args=args)
        first = await _invoke(session, args=args, approval=approval)
        second = await _invoke(session, args=args, approval=approval)
        ledger = list(await session.scalars(select(AgentToolLedger)))
        await session.commit()
    assert first == second
    assert first["overwritten"] is False
    assert len(ledger) == 1 and ledger[0].status == "succeeded"
    assert (tmp_path / "notes" / "a.md").read_text(encoding="utf-8") == "第一条"


async def test_write_file_digest_conflict_does_not_overwrite(
    session_factory, tmp_path, monkeypatch
):
    configure(monkeypatch, tmp_path)
    original = {"path": "a.txt", "content": "原文", "expected_version": None}
    async with session_factory() as session:
        approval = await _approval(session, args=original)
        await _invoke(session, args=original, approval=approval)
        await session.commit()
        with pytest.raises(tools.ToolRejected) as conflict:
            await tools.invoke(
                session,
                user_id="u1",
                name="write_workspace_file",
                args={"path": "a.txt", "content": "篡改"},
                run_id="r1",
                session_id="s1",
                invocation_id="call-1",
                approval_id=approval.id,
                approved=True,
                args_digest=tools.digest_args({"path": "a.txt", "content": "篡改"}),
            )
    assert conflict.value.code == "tool_ledger_conflict"
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "原文"


async def test_write_file_denies_symlinked_parent(session_factory, tmp_path, monkeypatch):
    outside = tmp_path.parent / "outside-dir"
    outside.mkdir(exist_ok=True)
    try:
        (tmp_path / "escape").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        outside.rmdir()
        pytest.skip(f"symlink creation is not available on this host: {exc}")
    configure(monkeypatch, tmp_path)
    args = {"path": "escape/a.txt", "content": "x", "expected_version": None}
    async with session_factory.begin() as session:
        approval = await _approval(session, args=args)
        with pytest.raises(tools.ToolRejected) as exc:
            await _invoke(session, args=args, approval=approval)
    assert exc.value.code == "path_denied"
    assert not (outside / "a.txt").exists()
    (tmp_path / "escape").unlink()
    outside.rmdir()


@pytest.mark.parametrize("file_changed", [False, True])
async def test_pending_file_effect_recovers_observed_result(
    session_factory, tmp_path, monkeypatch, file_changed,
):
    configure(monkeypatch, tmp_path)
    args = {"path": "journal.txt", "content": "Reviewed update", "expected_version": None}
    async with session_factory() as session:
        approval = await _approval(session, args=args)

        def stop_after_replace(*values):
            actual_replace(*values)
            raise InterruptedError("Test stops before committing the result")

        actual_replace = file_broker._replace
        with monkeypatch.context() as patch:
            patch.setattr(file_broker, "_replace", stop_after_replace)
            with pytest.raises(tools.ToolRejected) as interrupted:
                await _invoke(session, args=args, approval=approval)
            assert interrupted.value.code == "needs_review"
            await session.rollback()
        await session.refresh(approval)
        # The effect is visible on disk and the first transaction survived.
        ledger = await session.scalar(select(AgentToolLedger))
        assert ledger.status == "pending"
        assert (tmp_path / "journal.txt").read_text(encoding="utf-8") == "Reviewed update"

        def unexpected_replace(*_):
            pytest.fail("A recovered effect must not write the file again")

        monkeypatch.setattr(file_broker, "_replace", unexpected_replace)
        if file_changed:
            (tmp_path / "journal.txt").write_text("User edit", encoding="utf-8")
            with pytest.raises(tools.ToolRejected, match="review") as unknown:
                await _invoke(session, args=args, approval=approval, fence=2)
            assert unknown.value.persist
            assert ledger.status == "unknown"
            await session.commit()
            assert (tmp_path / "journal.txt").read_text(encoding="utf-8") == "User edit"
            return
        recovered = await _invoke(session, args=args, approval=approval, fence=2)
        await session.commit()
    assert recovered["version"] == hashlib.sha256(b"Reviewed update").hexdigest()


@pytest.mark.parametrize("matches", [False, True])
async def test_review_file_effect_compares_hash_without_write(
    session_factory, tmp_path, monkeypatch, matches,
):
    configure(monkeypatch, tmp_path)
    content = b"approved" if matches else b"edited"
    (tmp_path / "approved.txt").write_bytes(content)
    async with session_factory.begin() as session:
        policy = await file_broker._policy(session, "u1", "s1", "test-actor")
        ledger = AgentToolLedger(
            user_id="u1", session_id="s1", run_id="run", invocation_id="call",
            tool="write_workspace_file", args_digest="d" * 64, status="unknown",
            result={
                "path": "approved.txt", "bytes": 8, "before": None,
                "after": hashlib.sha256(b"approved").hexdigest(), "grant": policy.fingerprint,
            },
        )
        session.add(ledger)
        await session.flush()
        args = {"user_id": "u1", "effect_id": ledger.id, "token_id": "test-actor"}
        preview = await file_broker.review_effect(session, **args)
        assert preview["content"] == content.decode()
        if not matches:
            with pytest.raises(file_broker.BrokerRejected, match="do not match"):
                await file_broker.review_effect(session, **args, confirm=True)
        decision = await file_broker.review_effect(session, **args, confirm=matches)
        assert decision["status"] == ("succeeded" if matches else "denied")
    assert (tmp_path / "approved.txt").read_bytes() == content


async def test_evidence_deletion_preserves_file_review_without_exposing_content(
    session_factory, tmp_path, monkeypatch,
):
    configure(monkeypatch, tmp_path)
    text = b"review only by file version"
    path = tmp_path / "pending.txt"
    path.write_bytes(text)
    async with session_factory.begin() as db:
        policy = await file_broker._policy(db, "u1", "s1", "test-actor")
        run = AgentRun(id="r1", user_id="u1", session_id="s1", operation="agent_turn",
                       executor_kind="agent", request_key="pending-file", request_hash="h")
        ledger = AgentToolLedger(
            user_id="u1", session_id="s1", run_id="r1", invocation_id="pending-file",
            tool="write_workspace_file", args_digest="h", status="pending",
            result={
                "path": "pending.txt", "before": None, "after": hashlib.sha256(text).hexdigest(),
                "bytes": len(text), "grant": policy.fingerprint,
            },
        )
        db.add_all([run, ledger])
        await db.flush()
        effect_id = ledger.id
        epoch = await workflow.scope(db, "u1", workflow.DELETION, bump=True)
        await redact_old_evidence(db, "u1", epoch, "")
    async with session_factory.begin() as db:
        args = {"user_id": "u1", "effect_id": effect_id, "token_id": "test-actor"}
        view = await file_broker.review_effect(db, **args)
        assert view["content"] is None and view["actual_version"] == view["expected_version"]
        confirmed = await file_broker.review_effect(db, **args, confirm=True)
        assert confirmed["status"] == "succeeded"
    assert path.read_bytes() == text


async def test_create_if_absent_does_not_replace_concurrent_content(
    session_factory, tmp_path, monkeypatch,
):
    configure(monkeypatch, tmp_path)
    operation = "rename" if os.name == "nt" else "link"
    publish = getattr(os, operation)
    path = tmp_path / "race.txt"

    def concurrent_create(source, destination):
        path.write_text("editor", encoding="utf-8")
        return publish(source, destination)

    monkeypatch.setattr(file_broker.os, operation, concurrent_create)
    async with session_factory() as session:
        args = {"path": path.name, "content": "agent", "expected_version": None}
        approval = await _approval(session, args=args)
        with pytest.raises(tools.ToolRejected, match="File already exists"):
            await _invoke(session, args=args, approval=approval)
    assert path.read_text(encoding="utf-8") == "editor"


async def test_rejects_an_update_after_the_file_version_changes(
    session_factory, tmp_path, monkeypatch,
):
    configure(monkeypatch, tmp_path)
    path = tmp_path / "journal.txt"
    path.write_bytes(b"Updated in the editor")
    args = {
        "path": path.name, "content": "Approved text",
        "expected_version": hashlib.sha256(b"Earlier draft").hexdigest(),
    }
    async with session_factory() as session:
        approval = await _approval(session, args=args)
        with pytest.raises(tools.ToolRejected) as changed:
            await _invoke(session, args=args, approval=approval)
        assert changed.value.code == "file_version_conflict"
    assert path.read_bytes() == b"Updated in the editor"
