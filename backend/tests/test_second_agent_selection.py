"""Second audit S02/S04: run-scoped personal tool exposure and authorization."""

from app.runtime.agent import tools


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
