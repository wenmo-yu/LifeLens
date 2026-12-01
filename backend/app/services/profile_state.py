"""Profile freshness is shared by imports, profile builds and decision artifacts."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.evidence import Evidence
from app.models.profile import ProfileBuildState, ProfileItem


async def writable_build_state(session: AsyncSession, user_id: str) -> ProfileBuildState:
    """Called after acquiring the user's existing write scope."""
    state = await session.get(ProfileBuildState, user_id, populate_existing=True)
    if state is None:
        state = ProfileBuildState(user_id=user_id, evidence_revision=0, profile_revision=0)
        session.add(state)
        await session.flush()
    return state


async def record_evidence_change(session: AsyncSession, user_id: str) -> None:
    transaction = session.sync_session.get_transaction()
    marker = session.info.setdefault("profile_evidence_transactions", {})
    if transaction is not None and marker.get(user_id) is transaction:
        return
    state = await writable_build_state(session, user_id)
    state.evidence_revision += 1
    marker[user_id] = transaction


async def read_build_status(session: AsyncSession, user_id: str) -> dict:
    state = await session.get(ProfileBuildState, user_id, populate_existing=True)
    have_evidence = await session.scalar(
        select(Evidence.id).where(Evidence.user_id == user_id).limit(1)
    )
    if not have_evidence:
        status = "needs_evidence"
    elif state is None or state.built_from_evidence_revision is None:
        existing = await session.scalar(
            select(ProfileItem.id).where(ProfileItem.user_id == user_id).limit(1)
        )
        status = "legacy_unknown" if existing else "needs_build"
    elif state.built_from_evidence_revision != state.evidence_revision:
        status = "stale"
    else:
        status = "current"
    return {
        "status": status,
        "evidence_revision": state.evidence_revision if state else 0,
        "profile_revision": state.profile_revision if state else 0,
        "built_from_evidence_revision": state.built_from_evidence_revision if state else None,
    }
