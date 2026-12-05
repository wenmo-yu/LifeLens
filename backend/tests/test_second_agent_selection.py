"""Second audit S02/S04: run-scoped personal tool exposure and authorization."""

from uuid import uuid4

import pytest

from app.runtime.agent import personal_tools, store, tools
from app.schemas.personal_record import RecordInput, RecordUpdate
from app.services import personal_record


def test_personal_read_tools_are_hidden_by_default():
    names = {item["name"] for item in tools.definitions()}
    assert "get_personal_context" not in names
    assert "search_personal_sources" not in names
    assert "get_personal_context" not in tools.read_tools()


def test_personal_read_tools_can_be_exposed_for_authorized_run():
    names = {item["name"] for item in tools.definitions(personal_read_enabled=True)}
    assert {"get_personal_context", "search_personal_sources", "list_personal_claims"} <= names


def test_personal_selection_checks_purpose_and_ids():
    selection = {
        "purpose": "planning", "source_types": ["claim"],
        "claim_ids": ["allowed"], "record_ids": [],
    }
    assert tools.personal_selection_allowed(
        "list_personal_claims", {"purpose": "planning", "claim_ids": ["allowed"]}, selection,
    )
    assert not tools.personal_selection_allowed(
        "list_personal_claims", {"purpose": "self", "claim_ids": ["allowed"]}, selection,
    )
    assert not tools.personal_selection_allowed(
        "list_personal_claims", {"purpose": "planning", "claim_ids": ["other"]}, selection,
    )
    assert not tools.personal_selection_allowed(
        "search_personal_sources", {"query": "x", "source_types": ["record"]}, selection,
    )
    assert not tools.personal_selection_allowed("list_personal_claims", {}, None)


async def test_q04_search_and_ledger_do_not_expand_selected_sources(session_factory):
    owner = "selected-source-owner"
    async with session_factory.begin() as db:
        first = await personal_record.create_record(
            db, owner, str(uuid4()), RecordInput(body="已选合成记录"),
        )
        await personal_record.create_record(
            db, owner, str(uuid4()), RecordInput(body="同账号未选合成记录"),
        )
        selection = {"record_ids": [str(first.id)], "ledger_week": "2026-11-23"}
        fingerprint = await personal_tools.selection_fingerprint(db, owner, selection)
        result = await tools.invoke(
            db, user_id=owner, name="search_personal_sources", args={"query": "合成记录"},
            run_id=str(uuid4()), selected_personal_read=True, personal_selection=selection,
        )
        assert result["total"] == 1 and str(result["items"][0]["id"]) == str(first.id)
        assert not tools.personal_selection_allowed(
            "get_resource_ledger", {"week": "2026-11-30"}, selection,
        )
        assert tools.personal_selection_allowed(
            "get_resource_ledger", {"week": "2026-11-23"}, selection,
        )
        await personal_record.edit_record(
            db, owner, str(first.id), RecordUpdate(revision=1, body="内容修改"),
        )
        assert await personal_tools.selection_fingerprint(db, owner, selection) != fingerprint


async def test_agent_preview_and_history_are_bound_to_the_selected_version(session_factory):
    owner = "agent-followup-owner"
    async with session_factory.begin() as db:
        session = await store.create_session(db, user_id=owner, title="Synthetic")
        record = await personal_record.create_record(
            db, owner, str(uuid4()), RecordInput(body="已选原来的全文"),
        )
        selected = {"record_ids": [str(record.id)]}
        fingerprint = await personal_tools.selection_fingerprint(db, owner, selected)
        common = {"user_id": owner, "session_id": session.id, "token_id": None}
        private, _ = await store.submit_turn(
            db, **common, text="私有提问", request_key=str(uuid4()),
            personal_selection=selected, personal_fingerprint=fingerprint,
        )
        ordinary, _ = await store.submit_turn(
            db, **common, text="普通提问", request_key=str(uuid4()),
        )
        for run in (private, ordinary):
            await store.append_message(
                db, record=session, role="user", content=run.payload["text"], run_id=run.id,
            )
        regular = await store.read_messages(db, **{
            "user_id": owner, "session_id": session.id, "model_run_id": ordinary.id,
        })
        assert [message.content for message in regular] == ["普通提问"]
        scoped = await store.read_messages(
            db, user_id=owner, session_id=session.id, model_run_id=private.id,
            model_personal_snapshot=fingerprint,
        )
        assert [message.content for message in scoped] == ["私有提问"]
        await personal_record.edit_record(
            db, owner, str(record.id), RecordUpdate(body="来源修改后的全文", revision=1),
        )
        with pytest.raises(store.AgentConflict, match="选材已变化"):
            await store.submit_turn(
                db, **common, text="私有提问", request_key=str(uuid4()),
                personal_selection=selected, personal_fingerprint=fingerprint,
            )
        await personal_record.forget_record(db, owner, str(record.id), 2)
        remaining = await store.read_messages(db, user_id=owner, session_id=session.id)
        assert [message.content for message in remaining] == [
            "[内容已随关联个人资料清除]", "普通提问",
        ]
