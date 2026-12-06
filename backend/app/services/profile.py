from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.career_report import CareerReport
from app.models.evidence import Evidence
from app.models.profile import ProfileItem
from app.models.profile_suppression import ProfileSuppression
from app.profile.llm_extractor import extract_profile_with_fallback
from app.runtime.store import check_write_scope, read_scope
from app.services.personal_source_review import pending_projection_ids
from app.services.profile_state import writable_build_state


async def rebuild_profile(session: AsyncSession, user_id: str) -> list[ProfileItem]:
    source_epoch = await read_scope(session, user_id)
    blocked = await pending_projection_ids(session, user_id)
    evidence_result = await session.scalars(
        select(Evidence).where(Evidence.user_id == user_id, Evidence.id.not_in(blocked))
        .order_by(Evidence.created_at)
    )
    evidence = list(evidence_result)
    if not evidence:
        raise ValueError("Import evidence before rebuilding the profile")

    extracted = await extract_profile_with_fallback(evidence)
    await check_write_scope(session, user_id, expected=source_epoch, bump=True)
    live_ids = set(await session.scalars(select(Evidence.id).where(Evidence.user_id == user_id)))
    if not {record.id for record in evidence} <= live_ids:
        raise ValueError("Evidence changed during profile rebuild; please retry")
    confirmed_result = await session.scalars(
        select(ProfileItem).where(ProfileItem.user_id == user_id)
    )
    confirmed = [
        {
            "category": item.category,
            "name": item.name,
            "level": item.level,
            "confidence": item.confidence,
            "evidence_ids": item.evidence_ids,
            "details": item.details,
        }
        for item in confirmed_result
        if item.details.get("source") == "confirmed_user_update"
        and not blocked.intersection(item.evidence_ids)
    ]
    by_key = {(item["category"], item["name"].lower()): item for item in extracted}
    for item in confirmed:
        by_key[(item["category"], item["name"].lower())] = item
    # Removed items are tombstoned; never resurrect them from old evidence.
    suppression_result = await session.scalars(
        select(ProfileSuppression).where(ProfileSuppression.user_id == user_id)
    )
    suppressed = {
        (item.category, item.name.lower()) for item in suppression_result
    }
    extracted = [
        item
        for key, item in by_key.items()
        if (key[0], key[1]) not in suppressed
    ]
    await session.execute(delete(ProfileItem).where(ProfileItem.user_id == user_id))
    records = [ProfileItem(user_id=user_id, **item) for item in extracted]
    session.add_all(records)
    state = await writable_build_state(session, user_id)
    state.profile_revision += 1
    state.built_from_evidence_revision = state.evidence_revision
    # The profile is the basis for reports; once it changes, existing reports
    # no longer reflect the current picture and must be regenerated.
    reports = list(
        await session.scalars(
            select(CareerReport).where(
                CareerReport.user_id == user_id,
                CareerReport.is_stale.is_(False),
            )
        )
    )
    for report in reports:
        report.is_stale = True
    await session.commit()
    for record in records:
        await session.refresh(record)
    return records


async def read_profile(session: AsyncSession, user_id: str) -> list[ProfileItem]:
    result = await session.scalars(
        select(ProfileItem)
        .where(ProfileItem.user_id == user_id)
        .order_by(ProfileItem.category, ProfileItem.confidence.desc(), ProfileItem.name)
    )
    blocked = await pending_projection_ids(session, user_id)
    return [item for item in result if not blocked.intersection(item.evidence_ids)]
