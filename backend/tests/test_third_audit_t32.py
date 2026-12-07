"""Third audit T32: temporal claims, source review and selective disclosure.

B304: source correction must flag every current visible fragment of a claim,
not just the highest revision.
B305: deleting a claim from an earlier visible fragment must not be a
permanent CAS conflict when the entity revision is higher.
"""

from datetime import date

import pytest
from sqlalchemy import select

from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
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
async def test_source_correction_flags_all_visible_fragments(session_factory):
    """Z08: a single-value claim split into two live fragments must flag both."""
    async with session_factory.begin() as session:
        await profile.create_claim(session, "owner", draft(
            "long-term method", valid_from=date(2024, 1, 1),
        ), approved=True)
        await profile.create_claim(session, "owner", draft(
            "temporary method", valid_from=date(2025, 1, 1), valid_to=date(2026, 1, 1),
        ), approved=True)
        await session.flush()

        # The long-term claim now has two confirmed, currently-known fragments.
        all_versions = (await session.execute(
            select(PersonalClaimVersion).join(
                PersonalClaim, PersonalClaim.id == PersonalClaimVersion.claim_id
            ).where(
                PersonalClaim.subject_key == "preferences.learning_method",
                PersonalClaimVersion.known_to.is_(None),
            )
        )).scalars().all()
        fragments = [v for v in all_versions if v.value.get("text") == "long-term method"]
        assert len(fragments) == 2, "expected two preserved fragments"

        affected = await profile.flag_source_claims(session, "owner", "manual:profile")
        assert affected >= 2

        await session.flush()
        # Every formerly-live fragment must now have a proposed successor and
        # no longer remain a confirmed, currently-known value.
        still_live = (await session.execute(
            select(PersonalClaimVersion).where(
                PersonalClaimVersion.user_id == "owner",
                PersonalClaimVersion.known_to.is_(None),
                PersonalClaimVersion.approval_status == "confirmed",
            )
        )).scalars().all()
        long_term_live = [v for v in still_live if v.value.get("text") == "long-term method"]
        assert not long_term_live, "an old value fragment stayed confirmed after source correction"


@pytest.mark.asyncio
async def test_delete_from_older_visible_fragment_is_not_a_permanent_conflict(session_factory):
    """Z09: list-visible revision may be below entity revision; delete must still work."""
    async with session_factory.begin() as session:
        claim = await profile.create_claim(session, "owner", draft(
            "original method", valid_from=date(2024, 1, 1),
        ), approved=True)
        await profile.create_claim(session, "owner", draft(
            "temporary method", valid_from=date(2025, 1, 1), valid_to=date(2026, 1, 1),
        ), approved=True)
        await session.flush()

        # In 2024 the user sees the earlier preserved fragment (revision 2),
        # while the entity revision has advanced to 3.
        visible = await profile.list_claims(session, "owner", date(2024, 6, 1))
        older = [item for item in visible if item.value["text"] == "original method"]
        assert older, "expected the preserved earlier fragment"
        fragment_revision = older[0].revision
        row = await session.get(PersonalClaim, claim.id)
        assert row.revision > fragment_revision, "fixture must have entity > fragment revision"

        # B401: the old fragment revision is not an entity CAS. The client must
        # refresh and send the current entity revision; a clear conflict is
        # preferable to silently accepting an arbitrary historical fragment.
        with pytest.raises(profile.ClaimError, match="刷新"):
            await profile.forget_claim(session, "owner", claim.id, fragment_revision)
        await profile.forget_claim(session, "owner", claim.id, row.revision)
        await session.flush()
        row = await session.get(PersonalClaim, claim.id)
        assert row.deleted_at is not None
