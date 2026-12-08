"""Read-only resolver for the project's existing source-reference formats.

This adapter does not create a parallel memory store. It resolves a source ref
against the owning domain service and returns only owner-checked, currently
usable material. Third-party or withdrawn material is explicitly marked as not
allowed as user evidence.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_archive import ChatArchiveMessage, ChatInsight, ChatInsightCitation
from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.services import personal_profile as profile

PREFIXES = ("record:", "claim:", "import-item:", "interview:", "chat-insight:")


async def resolve(db: AsyncSession, owner: str, reference: str) -> dict:
    if not isinstance(reference, str) or ":" not in reference:
        raise LookupError("证据引用格式无效")
    kind, identifier = reference.split(":", 1)
    if not identifier or kind not in {prefix[:-1] for prefix in PREFIXES}:
        raise LookupError("不支持的证据引用")
    if kind == "chat-insight":
        return await _insight(db, owner, identifier)
    if kind == "record":
        return await _record(db, owner, identifier)
    if kind == "claim":
        return await _claim(db, owner, identifier)
    raise LookupError("该来源类型尚未提供只读解析器")


async def _insight(db: AsyncSession, owner: str, identifier: str) -> dict:
    row = await db.get(ChatInsight, identifier, populate_existing=True)
    if row is None or row.user_id != owner or row.status in ("withdrawn", "rejected"):
        raise LookupError("认知不存在或已撤回")
    citation = ChatInsightCitation
    valid = await db.execute(
        select(ChatArchiveMessage.text, ChatArchiveMessage.occurred_at)
        .join(citation, citation.message_id == ChatArchiveMessage.id)
        .where(
            citation.insight_id == row.id,
            ChatArchiveMessage.forgotten.is_(False),
        )
        .limit(1)
    )
    found = valid.first()
    if found is None:
        raise LookupError("认知已失去原文依据")
    claim = await db.get(PersonalClaim, row.claim_id) if row.claim_id else None
    return {
        "kind": "chat_insight",
        "source_id": row.id,
        "source_version": row.revision,
        "owner": owner,
        "subject": "self",
        "evidence_allowed": True,
        "subject_allowed": True,
        "observed_at": found[1],
        "known_at": row.created_at,
        "purpose": "self",
        "privacy_scope": "personal",
        "status": row.status,
        "level": row.level or "self_report",
        "excerpt": found[0][:400],
        "claim_id": row.claim_id,
        "claim_allowed": bool(claim and profile.allows_purpose(claim, "self")),
    }


async def _record(db: AsyncSession, owner: str, identifier: str) -> dict:
    row = await db.get(PersonalRecord, identifier, populate_existing=True)
    if row is None or row.user_id != owner or row.deleted_at is not None:
        raise LookupError("记录不存在或已删除")
    version = await db.get(PersonalRecordVersion, (row.id, row.revision))
    if version is None:
        raise LookupError("记录版本不可用")
    return {
        "kind": "record",
        "source_id": row.id,
        "source_version": row.revision,
        "owner": owner,
        "subject": "self",
        "evidence_allowed": True,
        "subject_allowed": True,
        "observed_at": version.event_date,
        "known_at": row.recorded_at,
        "purpose": "self",
        "privacy_scope": "personal",
        "status": "active",
        "level": "self_report",
        "excerpt": version.body[:400],
    }


async def _claim(db: AsyncSession, owner: str, identifier: str) -> dict:
    row = await db.get(PersonalClaim, identifier, populate_existing=True)
    if row is None or row.user_id != owner or row.deleted_at is not None:
        raise LookupError("陈述不存在或已撤回")
    version = await db.scalar(
        select(PersonalClaimVersion)
        .where(
            PersonalClaimVersion.claim_id == row.id,
            PersonalClaimVersion.user_id == owner,
            PersonalClaimVersion.known_to.is_(None),
            PersonalClaimVersion.approval_status == "confirmed",
        )
        .order_by(PersonalClaimVersion.revision.desc())
        .limit(1)
    )
    if version is None:
        raise LookupError("陈述当前版本不可用")
    return {
        "kind": "claim",
        "source_id": row.id,
        "source_version": row.revision,
        "owner": owner,
        "subject": "self",
        "evidence_allowed": True,
        "subject_allowed": True,
        "observed_at": version.valid_from,
        "known_at": version.known_from,
        "purpose": "self",
        "privacy_scope": row.privacy_scope,
        "status": "active",
        "level": "self_report",
        "excerpt": version.excerpt[:400],
        "allowed_purposes": list(row.allowed_purposes or []),
    }
