"""Third audit B306/B307: temporal query semantics and historical recall."""

from datetime import date

import pytest

from app.runtime.agent import personal_tools
from app.schemas.personal_profile import ClaimDraft
from app.schemas.personal_reflection import ContextSelection
from app.services import personal_profile as profile
from app.services import personal_reflection as reflection


def claim(text, **fields):
    payload = {
        "subject_key": "reflection.note", "kind": "reflection",
        "value": {"text": text}, "source_refs": ["manual:profile"],
        "privacy_scope": "personal",
    }
    payload.update(fields)
    return ClaimDraft(**payload)


@pytest.mark.asyncio
async def test_ended_historical_claim_is_searchable_by_its_period(session_factory):
    """Z12: an ended preference within the query window must be findable."""
    async with session_factory.begin() as db:
        historical = await profile.create_claim(db, "owner", claim(
            "过去的偏好", valid_from=date(2020, 1, 1), valid_to=date(2022, 1, 1),
        ), approved=True)
        await db.flush()

        result = await personal_tools.search_personal_sources(
            db, "owner", {"query": "过去的偏好", "since": "2021-01-01",
                          "until": "2021-12-31", "source_types": ["claim"]}, None,
        )
        assert any("过去的偏好" in item["source_excerpt"] for item in result["items"]), \
            "an ended claim inside the date window should be discoverable as history"
        assert not (await personal_tools.search_personal_sources(
            db, "owner", {"source_types": ["claim"]}, None,
        ))["items"]
        historical_selection = {
            "claim_ids": [historical.id], "claim_versions": {historical.id: historical.revision},
        }
        selected = await personal_tools.selection_snapshot(db, "owner", historical_selection)
        assert selected["claims"][0]["value"]["text"] == "过去的偏好"
        assert selected["claims"][0]["valid_to"] == "2022-01-01"
        pack = ContextSelection(**historical_selection)
        text = await reflection.preview_context_pack(db, "owner", pack)
        assert "过去的偏好" in text["markdown"] and "2022-01-01" in text["markdown"]
        await profile.update_claim_use(db, "owner", historical.id, historical.entity_revision,
                                       allowed_purposes=["self"])
        with pytest.raises(reflection.ReflectionConflict):
            await reflection.preview_context_pack(db, "owner", pack)


@pytest.mark.asyncio
async def test_historical_context_excludes_unknown_start_claims(session_factory):
    """Z11/Z22: explicit historical context must not fabricate unknown start dates."""
    async with session_factory.begin() as db:
        unknown = await profile.create_claim(db, "owner", claim(
            "起始未知的事实", date_precision="unknown",
        ), approved=True)
        await db.flush()

        context = await profile.context_view(
            db, "owner", "self", date(2020, 1, 1), None, strict_history=True,
        )
        assert unknown.id not in {item.id for item in context.claims}
