"""Third audit B309/Z15/Z16: recursive dependency checks on artifact export."""

from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from app.models.personal_profile import PersonalClaim
from app.schemas.personal_profile import ClaimDraft
from app.schemas.personal_reflection import ArtifactGenerate, ContextSelection, ReviewInput
from app.services import personal_profile as profile
from app.services import personal_reflection as reflection


def claim_draft(text):
    return ClaimDraft(
        subject_key="self_report.current_focus", kind="self_report",
        value={"text": text}, source_refs=["manual:profile"], privacy_scope="personal",
    )


@pytest.mark.asyncio
async def test_context_pack_export_rechecks_claim_purpose(session_factory):
    """Z15: revoking export from a claim blocks re-export of an old context pack."""
    async with session_factory.begin() as db:
        claim = await profile.create_claim(db, "owner", claim_draft("可导出的事实"), approved=True)
        await db.flush()
        preview = await reflection.preview_context_pack(
            db, "owner", ContextSelection(claim_ids=[claim.id]),
        )
        artifact = await reflection.generate_artifact(db, "owner", ArtifactGenerate(
            request_key=uuid4(), artifact_type="context_pack", title="上下文包",
            context_selection=ContextSelection(claim_ids=[claim.id]),
            preview_hash=preview["preview_hash"],
        ))
        await db.flush()
        # Export is allowed while the claim still permits it.
        await reflection.check_artifact_export(db, "owner", reflection._artifact_view(artifact))

        # The owner revokes export for this claim (but keeps the fact).
        row = await db.get(PersonalClaim, claim.id, populate_existing=True)
        row.allowed_purposes = ["self", "planning"]
        await db.flush()

        with pytest.raises(reflection.ReflectionConflict, match="不可导出|重新生成"):
            await reflection.check_artifact_export(db, "owner", reflection._artifact_view(artifact))


async def test_review_dependency_is_checked_before_export_preview(session_factory):
    owner = "review-export-owner"
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    period = today - timedelta(days=today.weekday())
    async with session_factory.begin() as db:
        claim = await profile.create_claim(
            db, owner, claim_draft("可导出的周期陈述"), approved=True,
        )
        review = await reflection.create_review(db, owner, ReviewInput(
            request_key=uuid4(), period_type="week", period_start=period,
            findings="引用陈述的合成观察", status="confirmed",
        ))
        assert review.input_snapshot["claims"][0]["id"] == claim.id
        selection = ContextSelection(review_id=review.id)
        preview = await reflection.preview_context_pack(db, owner, selection)
        assert "合成观察" in preview["markdown"]
        await profile.update_claim_use(db, owner, claim.id, claim.entity_revision,
                                       allowed_purposes=["self"])
        with pytest.raises(reflection.ReflectionConflict, match="不可导出"):
            await reflection.preview_context_pack(db, owner, selection)
