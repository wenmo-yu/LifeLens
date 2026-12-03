"""Second audit T21 regressions: temporal claims and personal context connection."""

from datetime import date

import pytest

from app.schemas.personal_profile import ClaimDraft
from app.services import personal_profile as profile


def draft(text: str, **fields):
    payload = {
        "subject_key": "preferences.learning_method",
        "kind": "preference",
        "value": {"text": text},
        "source_refs": ["manual:profile"],
        "privacy_scope": "personal",
    }
    payload.update(fields)
    return ClaimDraft(**payload)


@pytest.mark.asyncio
async def test_finite_past_claim_does_not_close_future_claim(session_factory):
    """S07/Q05: adding [2024,2026) must not close a [2027,∞) claim."""
    async with session_factory() as session:
        future = await profile.create_claim(session, "owner", draft(
            "future method", valid_from=date(2027, 1, 1),
        ), approved=True)
        await profile.create_claim(session, "owner", draft(
            "past method", valid_from=date(2024, 1, 1), valid_to=date(2026, 1, 1),
        ), approved=True)
        await session.commit()

        at_2025 = await profile.list_claims(session, "owner", date(2025, 6, 1))
        at_2028 = await profile.list_claims(session, "owner", date(2028, 1, 1))
        assert [item.value["text"] for item in at_2025] == ["past method"]
        assert [item.value["text"] for item in at_2028] == ["future method"]
        assert future.id in {item.id for item in at_2028}


@pytest.mark.asyncio
async def test_temporary_override_preserves_old_value_after_new_interval(session_factory):
    """S07/Q07: a temporary change must restore the original value afterwards."""
    async with session_factory() as session:
        await profile.create_claim(session, "owner", draft(
            "original method", valid_from=date(2026, 1, 1),
        ), approved=True)
        await profile.create_claim(session, "owner", draft(
            "temporary method", valid_from=date(2026, 6, 1), valid_to=date(2026, 9, 1),
        ), approved=True)
        await session.commit()

        assert [item.value["text"] for item in await profile.list_claims(
            session, "owner", date(2026, 3, 1),
        )] == ["original method"]
        assert [item.value["text"] for item in await profile.list_claims(
            session, "owner", date(2026, 7, 1),
        )] == ["temporary method"]
        assert [item.value["text"] for item in await profile.list_claims(
            session, "owner", date(2026, 10, 1),
        )] == ["original method"]


@pytest.mark.asyncio
async def test_expired_unknown_start_claim_excluded_from_current_context(session_factory):
    """S08/Q06: unknown start + past end is not a current statement."""
    async with session_factory() as session:
        expired = await profile.create_claim(session, "owner", draft(
            "expired undated statement", valid_to=date(2026, 1, 1), date_precision="unknown",
        ), approved=True)
        await session.commit()
        context = await profile.context_view(session, "owner", "self", date(2026, 6, 1), None)
        spec = await profile.spec_view(session, "owner")
        assert expired.id not in {item.id for item in context.claims}
        assert expired.id not in {item.id for item in spec.confirmed}


@pytest.mark.asyncio
async def test_personal_claims_are_readable_through_selected_tool(session_factory):
    """S01/Q01: confirmed claims can be selected for the assistant without copying to records."""
    from app.runtime.agent import personal_tools

    async with session_factory() as session:
        claim = await profile.create_claim(session, "owner", draft(
            "prefers written examples before practice",
        ), approved=True)
        await session.commit()
        result = await personal_tools.list_personal_claims(
            session, "owner", {"claim_ids": [claim.id]}, None,
        )
        assert result["claims"][0]["id"] == claim.id
        assert result["claims"][0]["value"]["text"] == "prefers written examples before practice"


@pytest.mark.asyncio
async def test_personal_claim_search_is_paginated_and_local(session_factory):
    """S03/Q03: source candidates are searchable beyond the recent-20 shortcut."""
    from app.runtime.agent import personal_tools

    async with session_factory() as session:
        for index in range(25):
            await profile.create_claim(session, "owner", draft(
                f"unique marker {index:02d} preference",
                subject_key="reflection.note",
            ), approved=True)
        await session.commit()
        first = await personal_tools.search_personal_sources(
            session, "owner", {"query": "marker", "offset": 0, "limit": 10}, None,
        )
        second = await personal_tools.search_personal_sources(
            session, "owner", {"query": "marker", "offset": 10, "limit": 10}, None,
        )
        assert len(first["items"]) == 10
        assert len(second["items"]) == 10
        assert not {item["id"] for item in first["items"]} & {
            item["id"] for item in second["items"]
        }
        assert first["total"] == 25
