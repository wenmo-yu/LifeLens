import json
import re
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm import get_llm_provider
from app.llm.provider import ModelUnavailable
from app.models.career_report import CareerReport
from app.models.profile import ProfileItem
from app.models.profile_suppression import ProfileSuppression
from app.models.profile_update import ProfileUpdateProposal
from app.profile.catalog import ROLE_ALIASES, SKILL_ALIASES
from app.runtime.index_outbox import try_index_now
from app.runtime.store import check_write_scope
from app.services.evidence import create_evidence_chunks
from app.services.profile_state import read_build_status, writable_build_state


class ProposedChange(BaseModel):
    action: str = Field(pattern="^(upsert|remove)$")
    category: str = Field(pattern="^(skill|experience|interest|target_role|preference)$")
    name: str = Field(min_length=1, max_length=255)
    level: int = Field(default=1, ge=1, le=5)
    confidence: float = Field(default=0.9, ge=0, le=1)


class ProposedChanges(BaseModel):
    changes: list[ProposedChange] = Field(default_factory=list, max_length=10)


def _canonical_name(raw: str) -> str:
    """Map a free-text mention back to a catalog key when possible.

    The extractor names profile items by catalog key (e.g. "AI Agent 开发"),
    while a correction message carries the user's own wording (e.g.
    "AI Agent 应用开发工作"). Removing by the raw wording never matched those
    items. Resolve known aliases so a remove actually deletes the item and
    tombstones the same key that rebuild will re-extract.
    """
    text = raw.strip().casefold()
    for canonical, aliases in {**ROLE_ALIASES, **SKILL_ALIASES}.items():
        candidates = (canonical, *aliases)
        if any(alias.casefold() in text or text in alias.casefold() for alias in candidates):
            return canonical
    return raw.strip()


def _deterministic_changes(message: str) -> list[dict]:
    changes: list[dict] = []
    remove_match = re.search(
        r"(?:不想|不再|取消|移除|删除)(?:做|从事|考虑)?\s*([^，。；;]+)", message
    )
    if remove_match:
        changes.append(
            {
                "action": "remove",
                "category": "target_role",
                "name": _canonical_name(remove_match.group(1)),
                "level": 1,
                "confidence": 1.0,
            }
        )
    # "我不再想做 X" contains the upsert trigger "想做 X". If a removal already
    # claimed this span, do not also emit an upsert for the same wording —
    # that would delete and re-add the item in one approval.
    remainder = message
    if remove_match:
        remainder = message.replace(remove_match.group(0), " ")
    target_match = re.search(
        r"(?:更希望|想做|目标是|转向)(?:做|从事)?\s*([^，。；;]+)", remainder
    )
    if target_match:
        changes.append(
            {
                "action": "upsert",
                "category": "target_role",
                "name": target_match.group(1).strip(),
                "level": 3,
                "confidence": 0.95,
            }
        )
    if not changes:
        changes.append(
            {
                "action": "upsert",
                "category": "preference",
                "name": message.strip()[:255],
                "level": 1,
                "confidence": 0.9,
            }
        )
    return changes


async def draft_changes(message: str, *, provider=None) -> list[dict]:
    changes, _ = await draft_changes_with_diagnostics(message, provider=provider)
    return changes


async def draft_changes_with_diagnostics(message: str, *, provider=None) -> tuple[list[dict], dict]:
    provider = provider or get_llm_provider("analysis")
    diagnostics = provider.diagnostics
    changes = _deterministic_changes(message)
    if diagnostics["provider"] != "demo":
        try:
            raw = await provider.generate_json(
                system_prompt=(
                    "把用户对长期职业画像的纠正转成最少量变更。不要执行，只输出待确认的变更。"
                    "目标岗位用 target_role，偏好用 preference。"
                ),
                user_prompt=json.dumps({"message": message}, ensure_ascii=False),
                schema=ProposedChanges.model_json_schema(),
                operation="profile_update_proposal",
            )
            parsed = ProposedChanges.model_validate(raw)
            if parsed.changes:
                changes = [item.model_dump() for item in parsed.changes]
        except Exception as exc:
            reason = exc.reason if isinstance(exc, ModelUnavailable) else type(exc).__name__
            diagnostics = {
                **diagnostics, "fallback": True, "status": "degraded", "fallback_reason": reason,
            }
    return changes, diagnostics


async def create_proposal(
    session: AsyncSession, *, user_id: str, message: str
) -> ProfileUpdateProposal:
    snapshot = await read_build_status(session, user_id)
    changes = await draft_changes(message)
    await check_write_scope(session, user_id)
    if await read_build_status(session, user_id) != snapshot:
        raise ValueError("Profile data changed. Create a new proposal.")
    proposal = ProfileUpdateProposal(
        user_id=user_id, message=message, changes=changes, input_snapshot=snapshot,
    )
    session.add(proposal)
    await session.commit()
    await session.refresh(proposal)
    return proposal


async def list_proposals(
    session: AsyncSession, *, user_id: str, status: str | None = None
) -> list[ProfileUpdateProposal]:
    query = select(ProfileUpdateProposal).where(ProfileUpdateProposal.user_id == user_id)
    if status:
        query = query.where(ProfileUpdateProposal.status == status)
    result = await session.scalars(query.order_by(ProfileUpdateProposal.created_at.desc()))
    return list(result)


async def decide_proposal(
    session: AsyncSession, *, proposal_id: str, approve: bool
) -> ProfileUpdateProposal:
    user_id = await session.scalar(
        select(ProfileUpdateProposal.user_id).where(ProfileUpdateProposal.id == proposal_id)
    )
    if user_id is None:
        raise LookupError("Profile update proposal not found")
    await check_write_scope(session, user_id, bump=approve)
    proposal = await session.scalar(
        select(ProfileUpdateProposal)
        .where(ProfileUpdateProposal.id == proposal_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if proposal is None:
        raise LookupError("Profile update proposal not found")
    if proposal.status != "pending":
        raise ValueError("This proposal has already been resolved")
    if approve:
        if proposal.input_snapshot != await read_build_status(session, user_id):
            raise ValueError("The profile proposal is out of date. Create a new proposal.")
        state = await writable_build_state(session, user_id)
        was_current = state.built_from_evidence_revision == state.evidence_revision
        evidence = await create_evidence_chunks(
            session,
            user_id=proposal.user_id,
            source_type="user_correction",
            source_name="confirmed-profile-update",
            content=proposal.message,
            metadata={"proposal_id": proposal.id},
            commit=False,
        )
        evidence_ids = [item.id for item in evidence]
        for change in proposal.changes:
            query = delete(ProfileItem).where(
                ProfileItem.user_id == proposal.user_id,
                ProfileItem.category == change["category"],
                ProfileItem.name == change["name"],
            )
            if change["action"] == "remove":
                await session.execute(query)
                # Tombstone the removal so rebuild_profile does not re-extract
                # the same item from the original evidence later.
                existing_suppression = await session.scalar(
                    select(ProfileSuppression).where(
                        ProfileSuppression.user_id == proposal.user_id,
                        ProfileSuppression.category == change["category"],
                        ProfileSuppression.name == change["name"],
                    )
                )
                if existing_suppression is None:
                    session.add(
                        ProfileSuppression(
                            user_id=proposal.user_id,
                            category=change["category"],
                            name=change["name"],
                        )
                    )
                continue
            # An explicit upsert of a previously removed item revives it: drop
            # its tombstone so the next rebuild keeps it.
            await session.execute(
                delete(ProfileSuppression).where(
                    ProfileSuppression.user_id == proposal.user_id,
                    ProfileSuppression.category == change["category"],
                    ProfileSuppression.name == change["name"],
                )
            )
            existing = await session.scalar(
                select(ProfileItem).where(
                    ProfileItem.user_id == proposal.user_id,
                    ProfileItem.category == change["category"],
                    ProfileItem.name == change["name"],
                )
            )
            if existing:
                existing.level = change["level"]
                existing.confidence = change["confidence"]
                existing.evidence_ids = list(dict.fromkeys(existing.evidence_ids + evidence_ids))
                existing.details = {**existing.details, "source": "confirmed_user_update"}
            else:
                session.add(
                    ProfileItem(
                        user_id=proposal.user_id,
                        category=change["category"],
                        name=change["name"],
                        level=change["level"],
                        confidence=change["confidence"],
                        evidence_ids=evidence_ids,
                        details={"source": "confirmed_user_update"},
                    )
                )
        # A confirmed profile change invalidates reports built on the old
        # profile; mark them stale so the UI can prompt regeneration.
        reports = list(
            await session.scalars(
                select(CareerReport).where(
                    CareerReport.user_id == proposal.user_id,
                    CareerReport.is_stale.is_(False),
                )
            )
        )
        for report in reports:
            report.is_stale = True
        state.profile_revision += 1
        if was_current:
            state.built_from_evidence_revision = state.evidence_revision
        proposal.status = "approved"
    else:
        proposal.status = "rejected"
    proposal.resolved_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(proposal)
    if approve:
        await try_index_now(session, [record.id for record in evidence])
    return proposal
