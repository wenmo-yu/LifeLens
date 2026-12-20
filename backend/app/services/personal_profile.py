"""Temporal personal claims, personal specification and controlled context."""

import base64
import hashlib
import json
from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_profile import (
    PersonalClaim,
    PersonalClaimVersion,
    PersonalImportBatch,
    PersonalImportMessage,
)
from app.runtime.store import check_write_scope, scope
from app.schemas.personal_profile import ClaimRead, ClaimUse, ContextRead, SpecRead

PERSONAL_CLAIM_DELETION = "personal-claim-deletion"
POLICY_VERSION = "s2-context-2"
CARDINALITY = {
    "preferences.learning_method": "single",
    "self_report.current_focus": "single",
    "self_report.import": "multi",
    "reflection.note": "multi",
}
PURPOSE_SCOPES = {
    "self": {"personal", "sensitive"},
    "planning": {"personal"},
    "export": {"personal", "sensitive"},
}
ACTIVE = {"proposed", "confirmed"}


class ClaimError(ValueError):
    pass


def allows_purpose(claim: PersonalClaim | ClaimRead, purpose: str) -> bool:
    return claim.privacy_scope in PURPOSE_SCOPES[purpose] and (
        claim.allowed_purposes is None or purpose in claim.allowed_purposes
    )


def for_context(claim: ClaimRead) -> ClaimRead:
    value = {key: item for key, item in claim.value.items() if key != "source_quote"}
    return claim.model_copy(update={"value": value})


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _cardinality(subject_key: str) -> str:
    if subject_key in CARDINALITY:
        return CARDINALITY[subject_key]
    if subject_key.startswith("custom."):
        return "multi"
    raise ClaimError("该主体键未在注册表中登记")


def _excerpt(value: dict[str, object]) -> str:
    text = value.get("text")
    if isinstance(text, str):
        return text[:400]
    return str(value)[:400]


def _view(row: PersonalClaim, version: PersonalClaimVersion) -> ClaimRead:
    return ClaimRead(
        id=version.claim_id,
        revision=version.revision,
        entity_revision=row.revision,
        version_revision=version.revision,
        subject_key=version.subject_key,
        kind=row.kind,  # type: ignore[arg-type]
        value=version.value,
        valid_from=version.valid_from,
        valid_to=version.valid_to,
        date_precision=version.date_precision,  # type: ignore[arg-type]
        known_from=_utc(version.known_from),
        known_to=_utc(version.known_to) if version.known_to else None,
        recorded_at=_utc(version.recorded_at),
        approval_status=version.approval_status,  # type: ignore[arg-type]
        source_refs=version.source_refs,
        supersedes_id=version.supersedes_id,
        privacy_scope=row.privacy_scope,  # type: ignore[arg-type]
        allowed_purposes=row.allowed_purposes,
        excerpt=version.context_excerpt,
        provenance=version.provenance,
    )


def _as_dict(payload: object) -> dict[str, object]:
    if hasattr(payload, "model_dump"):
        return payload.model_dump(mode="json")  # type: ignore[union-attr]
    if isinstance(payload, dict):
        return payload
    raise ClaimError("陈述内容格式无效")


def _claim_provenance(refs: list) -> str:
    """Server-side authority for a manually created Claim fragment.

    A ``finding:`` ref is a projection from AI cognition: model_derived, and the
    strict eligibility path applies. Any other entry through ``create_claim`` is
    a user-authored statement (manual_independent). Its source refs still drive
    exact correction/erasure propagation via SourceChange, independent of this
    label. Truly derived producers (Finding confirmation, model adoption) go
    through ``upsert_from_finding`` and are labelled model_derived there.
    """
    texts = [str(ref) for ref in refs if isinstance(ref, str)]
    if any(
        text.startswith("finding:") or text.startswith("chat-insight:")
        for text in texts
    ):
        return "model_derived"
    return "manual_independent"


async def _validate_sources(session: AsyncSession, user_id: str, refs: list) -> None:
    from app.models.personal_interview import PersonalInterview
    from app.services.personal_record import read_record

    for ref in refs:
        # Explicit user declarations are their own authority; they never pretend
        # to be a deleted chat/record source.
        if ref in {"manual:profile", "manual:independent_adoption"}:
            continue
        if not isinstance(ref, str):
            raise ClaimError("来源引用格式无效")
        kind, _, key = ref.partition(":")
        source_id, _, version = key.partition(":")
        if (
            kind == "record"
            and source_id
            and (not version or (version.isascii() and version.isdecimal() and len(version) <= 9))
        ):
            try:
                await read_record(session, user_id, source_id, int(version) if version else None)
            except LookupError:
                pass
            else:
                continue
        if kind in {"import", "import-item"} and source_id and version:
            query = (
                select(PersonalImportMessage.id)
                .join(
                    PersonalImportBatch,
                    PersonalImportMessage.batch_id == PersonalImportBatch.id,
                )
                .where(
                    PersonalImportBatch.user_id == user_id,
                    PersonalImportBatch.deleted_at.is_(None),
                    PersonalImportMessage.user_id == user_id,
                    PersonalImportMessage.batch_id == source_id,
                    PersonalImportMessage.primary_branch.is_(True),
                    PersonalImportMessage.role.in_(("user", "human", "我")),
                )
            )
            column = (
                PersonalImportMessage.id
                if kind == "import-item"
                else PersonalImportMessage.identity
            )
            query = query.where(column == version)
            exists = await session.scalar(query.limit(1))
            if exists is not None:
                continue
        if kind == "finding" and source_id and version and version.isdecimal():
            from app.models.personal_finding import FindingCitation, PersonalFinding
            from app.services.intelligence import source_refs as _refs

            finding = await session.get(PersonalFinding, source_id)
            if (
                finding is not None and finding.user_id == user_id
                # K05/R09: only a confirmed finding at the exact current
                # revision is live authority. Historical refs are migration
                # input only, never a new claim's proof.
                and finding.status == "confirmed"
                and finding.current_revision == int(version)
            ):
                citations = (await session.scalars(
                    select(FindingCitation).where(
                        FindingCitation.finding_id == finding.id,
                        FindingCitation.finding_revision == finding.current_revision,
                        FindingCitation.state == "active",
                        FindingCitation.role == "support",
                    )
                )).all()
                complete = bool(citations)
                for item in citations:
                    try:
                        await _refs.resolve(session, user_id, {
                            "kind": item.source_kind, "source_id": item.source_id,
                            "source_version": item.source_version,
                            "span_start": item.span_start, "span_end": item.span_end,
                            "span_hash": item.span_hash, "subject": item.subject,
                            "identity_revision": item.identity_revision,
                        })
                    except (_refs.RefError, LookupError, ValueError, KeyError, TypeError):
                        complete = False
                        break
                if complete:
                    continue
        if kind == "chat-insight" and source_id and (not version or version.isdecimal()):
            from app.models.chat_archive import ChatInsight, ChatInsightCitation

            item = await session.scalar(
                select(ChatInsight.id)
                .join(
                    ChatInsightCitation,
                    ChatInsightCitation.insight_id == ChatInsight.id,
                )
                .where(
                    ChatInsight.id == source_id,
                    ChatInsight.user_id == user_id,
                    ChatInsight.status == "confirmed",
                )
                .limit(1)
            )
            if item is not None:
                continue
        if kind == "interview" and source_id and version:
            row = await session.get(PersonalInterview, source_id, populate_existing=True)
            if row is not None and row.user_id == user_id and row.deleted_at is None:
                answer = row.answers.get(version) or {}
                if answer.get("answer") and not answer.get("skipped"):
                    continue
        raise ClaimError("来源不存在、已撤回或无法用于此陈述")


async def create_claim(
    session: AsyncSession,
    user_id: str,
    payload: object,
    *,
    approved: bool = False,
    request_key: str | None = None,
) -> ClaimRead:
    await check_write_scope(session, user_id)
    data = _as_dict(payload)
    use = ClaimUse(
        privacy_scope=data.get("privacy_scope") or "personal",
        allowed_purposes=data.get("allowed_purposes"),
    )
    precision = data.get("date_precision") or "unknown"
    if request_key:
        existing = await session.scalar(
            select(PersonalClaim).where(
                PersonalClaim.user_id == user_id,
                PersonalClaim.request_key == request_key,
            )
        )
        if existing is not None:
            if existing.deleted_at is not None:
                raise ClaimError("该陈述已撤回")
            first = await session.scalar(
                select(PersonalClaimVersion).where(
                    PersonalClaimVersion.claim_id == existing.id,
                    PersonalClaimVersion.revision == 1,
                )
            )
            if first is not None:
                # B31：同一幂等键必须对应同一 payload；不能静默返回不同内容的结果。
                expected = {
                    "subject_key": existing.subject_key,
                    "kind": existing.kind,
                    "value": first.value,
                    "valid_from": first.valid_from.isoformat() if first.valid_from else None,
                    "valid_to": first.valid_to.isoformat() if first.valid_to else None,
                    "privacy_scope": existing.privacy_scope,
                    "allowed_purposes": existing.allowed_purposes,
                    "date_precision": first.date_precision,
                    "source_refs": sorted(first.source_refs or []),
                }
                supplied = {
                    "subject_key": str(data.get("subject_key") or ""),
                    "kind": str(data.get("kind") or "self_report"),
                    "value": data.get("value") or {},
                    "valid_from": str(data.get("valid_from")) if data.get("valid_from") else None,
                    "valid_to": str(data.get("valid_to")) if data.get("valid_to") else None,
                    "privacy_scope": use.privacy_scope,
                    "allowed_purposes": use.allowed_purposes,
                    "date_precision": precision,
                    "source_refs": sorted(data.get("source_refs") or []),
                }
                if supplied != expected:
                    raise ClaimError("本次保存请求已用于其他陈述")
                return _view(existing, first)
    subject_key = str(data.get("subject_key") or "")
    if not subject_key or len(subject_key) > 120:
        raise ClaimError("主体键无效")
    cardinality = _cardinality(subject_key)
    value = data.get("value") or {}
    if not isinstance(value, dict) or not value:
        raise ClaimError("陈述内容不能为空")
    refs = data.get("source_refs") or []
    if not isinstance(refs, list) or len(refs) > 50:
        raise ClaimError("来源引用过多")
    await _validate_sources(session, user_id, refs)
    now = datetime.now(UTC)
    valid_from = data.get("valid_from")
    valid_to = data.get("valid_to")
    if isinstance(valid_from, str):
        valid_from = date.fromisoformat(valid_from)
    if isinstance(valid_to, str):
        valid_to = date.fromisoformat(valid_to)
    if valid_from and valid_to and valid_from >= valid_to:
        raise ClaimError("有效区间顺序错误")
    kind = data.get("kind") or "self_report"

    if approved and cardinality == "single":
        await _supersede(session, user_id, subject_key, now, valid_from, valid_to)

    row = PersonalClaim(
        id=str(uuid4()),
        user_id=user_id,
        request_key=request_key or str(uuid4()),
        subject_key=subject_key,
        kind=str(kind),
        privacy_scope=use.privacy_scope,
        allowed_purposes=use.allowed_purposes,
        revision=1,
        created_at=now,
    )
    session.add(row)
    version = PersonalClaimVersion(
        claim_id=row.id,
        revision=1,
        user_id=user_id,
        subject_key=subject_key,
        value=value,
        valid_from=valid_from,
        valid_to=valid_to,
        date_precision=str(precision),
        known_from=now,
        known_to=None,
        recorded_at=now,
        approval_status="confirmed" if approved else "proposed",
        source_refs=refs,
        supersedes_id=None,
        context_excerpt=_excerpt(value),
        provenance=_claim_provenance(refs),
    )
    session.add(version)
    return _view(row, version)


def _overlaps(
    old_from: date | None,
    old_to: date | None,
    new_from: date | None,
    new_to: date | None,
) -> bool:
    """Half-open interval overlap; None means unbounded on that side."""
    if old_to is not None and new_from is not None and old_to <= new_from:
        return False
    if new_to is not None and old_from is not None and new_to <= old_from:
        return False
    return True


def _preserved_intervals(
    old_from: date | None,
    old_to: date | None,
    new_from: date | None,
    new_to: date | None,
) -> list[tuple[date | None, date | None]]:
    """Fragments of an old interval left valid after a partial new coverage.

    This is the single source of the S07/Q05 double-time split, shared by
    ``_supersede`` and the M1 Finding confirmation path so the two can never
    diverge (e.g. losing a 9am or Nov-Dec remainder).
    """
    preserved: list[tuple[date | None, date | None]] = []
    if new_from is not None and (old_from is None or old_from < new_from):
        if new_to is None or old_from is None or old_from < new_to:
            preserved.append((old_from, new_from))
    if new_to is not None and (old_to is None or new_to < old_to):
        if new_from is None or old_to is None or new_from < old_to:
            preserved.append((new_to, old_to))
    return preserved


async def _supersede(
    session: AsyncSession,
    user_id: str,
    subject_key: str,
    now: datetime,
    new_valid_from: date | None = None,
    new_valid_to: date | None = None,
) -> None:
    if new_valid_from and new_valid_to and new_valid_from >= new_valid_to:
        raise ClaimError("有效区间顺序错误")
    result = await session.execute(
        select(PersonalClaim, PersonalClaimVersion)
        .join(PersonalClaimVersion, PersonalClaimVersion.claim_id == PersonalClaim.id)
        .where(
            PersonalClaim.user_id == user_id,
            PersonalClaim.deleted_at.is_(None),
            PersonalClaim.subject_key == subject_key,
            PersonalClaimVersion.approval_status == "confirmed",
            PersonalClaimVersion.known_to.is_(None),
        )
    )
    for claim, version in result.all():
        # S07/Q05：只有真正重叠的区间才关闭旧知识版本；补录不相交的过去或
        # 未来陈述不能影响另一段时间的有效性。
        if not _overlaps(version.valid_from, version.valid_to, new_valid_from, new_valid_to):
            continue
        version.known_to = now
        # S07/Q07：若新值只覆盖旧区间的一部分，保留新区间前后仍由旧值成立的
        # 片段，作为“现在知道的历史”版本，而不是改写原版本。
        preserved = _preserved_intervals(
            version.valid_from, version.valid_to, new_valid_from, new_valid_to
        )
        if not preserved:
            claim.revision += 1
            continue
        latest = await session.scalar(
            select(PersonalClaimVersion.revision)
            .where(PersonalClaimVersion.claim_id == claim.id)
            .order_by(PersonalClaimVersion.revision.desc())
            .limit(1)
        )
        revision = max(claim.revision, latest or 0)
        from app.services import personal_dependency as _dependency

        for valid_from, valid_to in preserved:
            revision += 1
            session.add(
                PersonalClaimVersion(
                    claim_id=claim.id,
                    revision=revision,
                    user_id=user_id,
                    subject_key=subject_key,
                    value=version.value,
                    valid_from=valid_from,
                    valid_to=valid_to,
                    date_precision=version.date_precision,
                    known_from=now,
                    known_to=None,
                    recorded_at=version.recorded_at,
                    approval_status="confirmed",
                    source_refs=version.source_refs,
                    supersedes_id=claim.id,
                    context_excerpt=version.context_excerpt,
                    provenance=version.provenance,
                )
            )
            # K04: keep the preserved interval's legal inputs on its new version.
            await _dependency.clone_edges(
                session, user_id, "claim", claim.id, version.revision, revision,
            )
        claim.revision = revision


async def _versions(
    session: AsyncSession,
    user_id: str,
    claim_ids: list[str] | None = None,
) -> list[tuple[PersonalClaim, PersonalClaimVersion]]:
    query = (
        select(PersonalClaim, PersonalClaimVersion)
        .join(PersonalClaimVersion, PersonalClaimVersion.claim_id == PersonalClaim.id)
        .where(
            PersonalClaim.user_id == user_id,
            PersonalClaim.deleted_at.is_(None),
        )
        .order_by(PersonalClaim.subject_key, PersonalClaim.id, PersonalClaimVersion.revision)
    )
    if claim_ids is not None:
        query = query.where(PersonalClaim.id.in_(claim_ids))
    result = await session.execute(query)
    return [(row, version) for row, version in result.all()]


def _latest(
    items: list[tuple[PersonalClaim, PersonalClaimVersion]],
) -> list[tuple[PersonalClaim, PersonalClaimVersion]]:
    current: dict[str, tuple[PersonalClaim, PersonalClaimVersion]] = {}
    for row, version in items:
        current[row.id] = (row, version)
    return list(current.values())


def _matching(
    items: list[tuple[PersonalClaim, PersonalClaimVersion]],
    valid_at: date,
    known_at: datetime,
    *,
    strict_history: bool = False,
) -> list[tuple[PersonalClaim, PersonalClaimVersion]]:
    """Pick the latest knowledge version visible for the requested time points."""
    matches: dict[str, tuple[PersonalClaim, PersonalClaimVersion]] = {}
    for row, version in items:
        known_from = _utc(version.known_from)
        known_to = _utc(version.known_to) if version.known_to else None
        if known_from > known_at or (known_to and known_at >= known_to):
            continue
        # S08/Q06：结束日期是无条件的半开区间边界。未知起始日期不能让已过期
        # 的陈述继续进入当前 context；严格历史查询仍不得伪造未知起始时间。
        if version.valid_to is not None and valid_at >= version.valid_to:
            continue
        if version.valid_from is not None:
            if version.valid_from > valid_at:
                continue
        elif strict_history:
            continue
        current = matches.get(row.id)
        if current is None or version.revision > current[1].revision:
            matches[row.id] = (row, version)
    return list(matches.values())


async def search_claims_overlapping(
    session: AsyncSession,
    user_id: str,
    since: date | None,
    until: date | None,
) -> list[ClaimRead]:
    """B307/Z12: find currently-known claims whose validity overlaps a period.

    Unlike list_claims (a single point in time), this surfaces ended historical
    values when the search window intersects their valid interval, and labels
    the date basis for values without an event date.
    """
    if since is None and until is None:
        claims = await list_claims(session, user_id)
        return [item for item in claims if item.approval_status == "confirmed"]
    result: list[ClaimRead] = []
    for row, version in await _versions(session, user_id):
        if version.approval_status != "confirmed" or version.known_to is not None:
            continue
        if since is not None and version.valid_to is not None and version.valid_to <= since:
            continue
        start = version.valid_from or _utc(version.known_from).date()
        if version.valid_from is None and since is not None and start < since:
            continue
        if until is not None and start > until:
            continue
        result.append(_view(row, version))
    return result


async def list_claims(
    session: AsyncSession,
    user_id: str,
    valid_at: date | None = None,
    known_at: datetime | None = None,
    *,
    strict_history: bool = False,
    claim_ids: list[str] | None = None,
) -> list[ClaimRead]:
    if valid_at is None:
        from app.services.personal_calendar import load

        valid_at = (await load(session, user_id)).today(datetime.now(UTC))
    known_at = _utc(known_at) if known_at else datetime.now(UTC)
    items = await _versions(session, user_id, claim_ids)
    matched = _matching(items, valid_at, known_at, strict_history=strict_history)
    result = [_view(row, version) for row, version in matched]
    return sorted(result, key=lambda item: (item.subject_key, item.id))


async def read_claim(
    session: AsyncSession,
    user_id: str,
    claim_id: str,
    revision: int | None = None,
) -> ClaimRead:
    row = await session.scalar(
        select(PersonalClaim).where(
            PersonalClaim.id == claim_id,
            PersonalClaim.user_id == user_id,
            PersonalClaim.deleted_at.is_(None),
        )
    )
    if row is None:
        raise LookupError("找不到这条陈述")
    query = select(PersonalClaimVersion).where(PersonalClaimVersion.claim_id == claim_id)
    if revision is None:
        selected = (
            (await session.execute(query.order_by(PersonalClaimVersion.revision.desc()).limit(1)))
            .scalars()
            .first()
        )
    else:
        selected = (
            (await session.execute(query.where(PersonalClaimVersion.revision == revision)))
            .scalars()
            .first()
        )
    if selected is None:
        raise LookupError("找不到该陈述版本")
    return _view(row, selected)


_EDGE_KIND_ALIASES = {
    "chat-insight": "chat_insight", "interview": "interview_answer",
    "review-feedback": "review_feedback", "import-item": "import_item",
}


async def _required_refs(session: AsyncSession, source_refs: list | None) -> list[dict]:
    """Exact input nodes a derived fragment was confirmed from.

    ``finding:`` is a cognition link, not a dependency edge; the claim's real
    inputs are the verified raw sources registered at confirmation. Imported
    refs store a batch/identity pair while the edge stores the message id and
    content version, so resolve that pair before comparing exact nodes.
    """
    refs: list[dict] = []
    for ref in source_refs or []:
        if not isinstance(ref, str) or ref.startswith("manual:") or ref.startswith("finding:"):
            continue
        kind, _, rest = ref.partition(":")
        source_id, _, version = rest.partition(":")
        if not kind or not source_id:
            continue
        if kind in ("import-item", "import"):
            batch, _, identity = source_id.partition(":")
            row = await session.scalar(
                select(PersonalImportMessage).where(
                    PersonalImportMessage.identity == identity,
                    PersonalImportMessage.batch_id == batch,
                ).limit(1)
            )
            if row is None:
                continue
            source_id, version = row.id, row.content_version
        refs.append({
            "kind": _EDGE_KIND_ALIASES.get(kind, kind),
            "source_id": source_id,
            "source_version": version or "1",
        })
    return refs


async def selected_claims(
    session: AsyncSession,
    user_id: str,
    identifiers: list[str],
    purpose: str,
    versions: dict[str, int] | None = None,
) -> list[ClaimRead]:
    """Resolve exact knowledge fragments for explicit selections; older clients use today's view."""
    versions = versions or {}
    if not versions.keys() <= set(identifiers):
        raise ClaimError("陈述版本必须对应已选陈述")
    unpinned = [identifier for identifier in identifiers if identifier not in versions]
    current = (
        {item.id: item for item in await list_claims(session, user_id, claim_ids=unpinned)}
        if unpinned
        else {}
    )
    result = []
    for identifier in identifiers:
        item = (
            await read_claim(session, user_id, identifier, versions[identifier])
            if identifier in versions
            else current.get(identifier)
        )
        if (
            item is None
            or item.known_to is not None
            or item.approval_status != "confirmed"
            or not allows_purpose(item, purpose)
        ):
            raise LookupError("所选陈述版本或用途已变化，请重新选择")
        # Every business consumer (assistant, planning, reflection) resolves
        # through the single eligibility gate. Provenance is derived from the
        # claim's own source refs (manual: = independent user statement), never
        # inferred from a missing dependency row.
        from app.services import personal_dependency as dependency

        source_refs = getattr(item, "source_refs", None) or []
        if await dependency.eligibility(
            session, user_id, "claim", item.id, item.version_revision,
            persisted_provenance=getattr(item, "provenance", None),
            source_refs=source_refs,
            refs=await _required_refs(session, source_refs),
        ) != "allowed":
            raise LookupError("该陈述的来源依据已失效，请重新核对")
        result.append(item)
    return result


async def decide_claim(
    session: AsyncSession,
    user_id: str,
    claim_id: str,
    revision: int,
    decision: str,
    entity_revision: int | None = None,
) -> ClaimRead:
    await check_write_scope(session, user_id)
    row = await session.scalar(
        select(PersonalClaim).where(
            PersonalClaim.id == claim_id,
            PersonalClaim.user_id == user_id,
            PersonalClaim.deleted_at.is_(None),
        )
    )
    if row is None:
        raise LookupError("找不到这条陈述")
    if decision == "confirm":
        from app.models.chat_archive import ChatInsight

        refs = await session.scalars(
            select(PersonalClaimVersion.source_refs).where(
                PersonalClaimVersion.claim_id == claim_id,
                PersonalClaimVersion.known_to.is_(None),
            )
        )
        for item in refs.all():
            for ref in item or []:
                if not isinstance(ref, str) or not ref.startswith("chat-insight:"):
                    continue
                insight_id = ref.split(":", 2)[1]
                insight = await session.get(ChatInsight, insight_id)
                if insight is not None and insight.status not in ("confirmed",):
                    raise ClaimError("该陈述仍由待核对聊天认知支持，请在认知中心复核")
    current = await session.scalar(
        select(PersonalClaimVersion).where(
            PersonalClaimVersion.claim_id == claim_id,
            PersonalClaimVersion.revision == revision,
        )
    )
    if current is None or current.known_to is not None:
        raise ClaimError("陈述版本不存在")
    if decision == "confirm" and current.provenance == "legacy_unknown":
        # F3: a quarantined legacy fragment cannot be confirmed into current
        # authority without provable evidence. Do not fake success.
        raise ClaimError(
            "该历史陈述的来源无法自动核对，请新建独立陈述或从认知中心重新确认"
        )
    if decision == "confirm":
        # R09: re-confirmation inherits only a COMPLETE, still-live input set.
        from app.services import personal_dependency as _dependency

        required = await _required_refs(session, current.source_refs)
        if required and await _dependency.eligibility(
            session, user_id, "claim", row.id, current.revision,
            persisted_provenance=current.provenance,
            source_refs=current.source_refs, refs=required,
        ) != "allowed":
            raise ClaimError("该陈述的必要来源不完整或已失效，请重新核对后再确认")
    latest = await session.scalar(
        select(PersonalClaimVersion.revision)
        .where(PersonalClaimVersion.claim_id == claim_id)
        .order_by(PersonalClaimVersion.revision.desc())
        .limit(1)
    )
    if (entity_revision is None and revision != latest) or (
        entity_revision is not None and row.revision != entity_revision
    ):
        raise ClaimError("陈述已在其他窗口处理，请重新读取")
    now = datetime.now(UTC)
    current.known_to = now
    if decision == "confirm" and _cardinality(row.subject_key) == "single":
        await _supersede(
            session, user_id, row.subject_key, now, current.valid_from, current.valid_to
        )
    latest_revision = await session.scalar(
        select(PersonalClaimVersion.revision)
        .where(PersonalClaimVersion.claim_id == claim_id)
        .order_by(PersonalClaimVersion.revision.desc())
        .limit(1)
    )
    row.revision = max(row.revision, latest_revision or 0) + 1
    version = PersonalClaimVersion(
        claim_id=row.id,
        revision=row.revision,
        user_id=user_id,
        subject_key=row.subject_key,
        value=current.value,
        valid_from=current.valid_from,
        valid_to=current.valid_to,
        date_precision=current.date_precision,
        known_from=now,
        known_to=now if decision == "reject" else None,
        recorded_at=current.recorded_at,
        approval_status="confirmed" if decision == "confirm" else "rejected",
        source_refs=current.source_refs,
        supersedes_id=(
            row.id if decision == "confirm" and current.approval_status == "confirmed" else None
        ),
        context_excerpt=current.context_excerpt,
        provenance=current.provenance,
    )
    session.add(version)
    if decision == "confirm":
        # K04: the re-confirmed version inherits the exact legal inputs of the
        # version it re-confirms; rejecting a candidate must not silently
        # unground the remaining knowledge.
        from app.services import personal_dependency as _dependency

        await _dependency.clone_edges(
            session, user_id, "claim", row.id, current.revision, version.revision,
        )
    return _view(row, version)


async def update_claim_use(
    session: AsyncSession,
    user_id: str,
    claim_id: str,
    revision: int,
    *,
    privacy_scope: str | None = None,
    allowed_purposes: list[str] | None = None,
    privacy_scope_set: bool = False,
    allowed_purposes_set: bool = True,
) -> ClaimRead:
    """B308/Z14/B406：就地更新陈述用途，不重建事实、不改写有效期。

    实体版本只用于 CAS；片段版本定位不可变知识片段。未提交的字段保持原
    值，显式空列表表示禁止任何用途，显式 null 恢复默认用途策略。无实质
    变化不制造新版本；有变化时实体版本取实体与片段的最大值后单调推进。
    """
    from app.schemas.personal_profile import ClaimUse as _ClaimUse

    await check_write_scope(session, user_id)
    row = await session.scalar(
        select(PersonalClaim).where(
            PersonalClaim.id == claim_id,
            PersonalClaim.user_id == user_id,
            PersonalClaim.deleted_at.is_(None),
        )
    )
    if row is None:
        raise LookupError("找不到这条陈述")
    if row.revision != revision:
        raise ClaimError("陈述版本已变化，请重新读取")
    current = await session.scalar(
        select(PersonalClaimVersion)
        .where(
            PersonalClaimVersion.claim_id == claim_id,
            PersonalClaimVersion.known_to.is_(None),
        )
        .order_by(PersonalClaimVersion.revision.desc())
        .limit(1)
    )
    if current is None:
        raise ClaimError("找不到该陈述的当前版本")

    effective_scope = privacy_scope if privacy_scope_set else row.privacy_scope
    effective_purposes = allowed_purposes if allowed_purposes_set else row.allowed_purposes
    if effective_scope is None:
        raise ClaimError("隐私范围不能为空")
    use = _ClaimUse(privacy_scope=effective_scope, allowed_purposes=effective_purposes)
    if use.privacy_scope == row.privacy_scope and use.allowed_purposes == row.allowed_purposes:
        return _view(row, current)

    row.privacy_scope = use.privacy_scope
    row.allowed_purposes = use.allowed_purposes
    latest = await session.scalar(
        select(PersonalClaimVersion.revision)
        .where(PersonalClaimVersion.claim_id == claim_id)
        .order_by(PersonalClaimVersion.revision.desc())
        .limit(1)
    )
    row.revision = max(row.revision, latest or 0) + 1
    await scope(session, user_id, bump=True)
    return _view(row, current)


async def forget_claim(
    session: AsyncSession,
    user_id: str,
    claim_id: str,
    revision: int,
    *,
    entity_revision: int | None = None,
) -> None:
    await check_write_scope(session, user_id)
    row = await session.scalar(
        select(PersonalClaim).where(
            PersonalClaim.id == claim_id,
            PersonalClaim.user_id == user_id,
            PersonalClaim.deleted_at.is_(None),
        )
    )
    if row is None:
        raise LookupError("找不到这条陈述")
    # B401/Z09：删除作用于整条陈述，只对当前实体版本做 CAS。旧客户端可
    # 继续传 revision，但只有当它恰好等于当前实体版本时才接受；任意历史
    # 片段版本不得冒充实体 CAS。
    expected = revision if entity_revision is None else entity_revision
    if expected != row.revision:
        raise ClaimError("陈述版本已变化，请刷新后重新读取实体版本")
    await _withdraw_claims(session, user_id, [row])


async def flag_source_claims(session: AsyncSession, user_id: str, source: str) -> int:
    """S10/B304：来源普通修正时把已确认陈述转为待复核，不删除独立确认的事实。

    有限期覆盖可让同一个 claim 同时存在多个 known_to=None 的当前可见片段。
    必须遍历全部片段并一次性分配单调版本，否则较早区间仍以 confirmed 身份
    留在当前已知视图中。
    """
    rows = await _versions(session, user_id)
    affected = 0
    now = datetime.now(UTC)
    # Collect every still-live confirmed fragment referencing the source, grouped
    # by claim so we can allocate revisions monotonically without PK collisions.
    todo: dict[str, tuple[PersonalClaim, list[PersonalClaimVersion]]] = {}
    for claim, version in rows:
        if version.approval_status != "confirmed" or version.known_to is not None:
            continue
        refs = version.source_refs or []
        if not any(
            isinstance(ref, str) and (ref == source or ref.startswith(source + ":")) for ref in refs
        ):
            continue
        todo.setdefault(claim.id, (claim, []))[1].append(version)
    for claim_id, (claim, fragments) in todo.items():
        latest = await session.scalar(
            select(PersonalClaimVersion.revision)
            .where(PersonalClaimVersion.claim_id == claim_id)
            .order_by(PersonalClaimVersion.revision.desc())
            .limit(1)
        )
        # B402/Z02：实体版本与片段版本是两个独立序列；两者都只能单调前进。
        revision = max(claim.revision, latest or 0)
        for version in fragments:
            version.known_to = now
            revision += 1
            proposed = PersonalClaimVersion(
                claim_id=claim_id,
                revision=revision,
                user_id=user_id,
                subject_key=version.subject_key,
                value=version.value,
                valid_from=version.valid_from,
                valid_to=version.valid_to,
                date_precision=version.date_precision,
                known_from=now,
                known_to=None,
                recorded_at=version.recorded_at,
                approval_status="proposed",
                source_refs=version.source_refs,
                supersedes_id=claim_id,
                context_excerpt=version.context_excerpt,
                provenance=version.provenance,
            )
            session.add(proposed)
            # R09: the proposed fragment inherits the SAME complete live input
            # set. clone_edges copies only active edges, so an already-invalid
            # input is never revived by a source correction.
            from app.services import personal_dependency as _dependency

            await _dependency.clone_edges(
                session, user_id, "claim", claim_id, version.revision, revision,
            )
            affected += 1
        claim.revision = revision
    return affected


ERASED_CLAIM = "[已按隐私请求擦除]"


def _cites_source(refs: list | None, prefixes: list[str]) -> bool:
    """Exact prefix match for claim source refs (``kind:id[:version]``)."""
    for ref in refs or []:
        if not isinstance(ref, str):
            continue
        if any(ref == prefix or ref.startswith(prefix + ":") for prefix in prefixes):
            return True
    return False


async def erase_source_claim_fragments(
    session: AsyncSession, user_id: str, prefixes: list[str],
) -> dict:
    """K12: close and redact every claim fragment that cites an erased source.

    Previous behaviour closed only live fragments and kept their ``value`` and
    ``context_excerpt`` intact, so the erased text stayed readable in history and
    export. Every version that actually cites the source is now closed (when it
    was still live) and its generated body is replaced by an irreversible
    tombstone. A ``manual_independent`` fragment is the user's own words - the
    source was only an association - so its text is preserved; derived or
    legacy-unknown bodies cannot be proven unrelated and are redacted (INV09).

    Returns the affected claim ids, the fragments that became empty, and counts.
    Callers still own the claim-level soft delete and projection invalidation.
    """
    from sqlalchemy import update as _update

    from app.models.personal_dependency import PersonalDependency

    rows = await _versions(session, user_id)
    now = datetime.now(UTC)
    claim_ids: set[str] = set()
    closed = erased = 0
    for claim, version in rows:
        if not _cites_source(version.source_refs, prefixes):
            continue
        claim_ids.add(claim.id)
        if version.known_to is None:
            version.known_to = now
            closed += 1
            # Its exact downstream edges must not remain usable for current use.
            await session.execute(_update(PersonalDependency).where(
                PersonalDependency.owner_id == user_id,
                PersonalDependency.child_kind == "claim",
                PersonalDependency.child_id == claim.id,
                PersonalDependency.child_version == str(version.revision),
                PersonalDependency.state == "active",
            ).values(state="invalidated", invalidated_at=now, reason="来源已撤回"[:200]))
        if (
            version.provenance != "manual_independent"
            and (
                version.value != {"text": ERASED_CLAIM}
                or version.context_excerpt != ERASED_CLAIM
            )
        ):
            version.value = {"text": ERASED_CLAIM}
            version.context_excerpt = ERASED_CLAIM
            erased += 1
    live: dict[str, bool] = {}
    for claim, version in rows:
        live[claim.id] = live.get(claim.id, False) or version.known_to is None
    emptied = {claim_id for claim_id in claim_ids if not live.get(claim_id, False)}
    await session.flush()
    return {
        "claim_ids": claim_ids,
        "emptied": emptied,
        "fragments_closed": closed,
        "fragments_erased": erased,
    }


async def withdraw_source_claims(session: AsyncSession, user_id: str, source: str) -> dict:
    """Close only the knowledge fragments that actually cite ``source``.

    K11: a source withdrawal must not delete every version of a claim that also
    holds unrelated legal fragments. Matching CURRENT fragments are closed
    (known_to=now) and their edges invalidated; history is preserved. Only when
    a claim has no remaining live fragment is the claim itself soft-deleted.
    Independent fragments (``manual:`` sources) never reference this prefix and
    are therefore untouched.

    K12: closing a fragment is not enough - the generated value/excerpt must be
    purged too, and every model/agent copy that selected the claim must be
    revoked, otherwise the erased text remains readable through history, export
    or a finished run.
    """
    from sqlalchemy import update as _update

    from app.models.personal_finding import PersonalFinding
    from app.services.personal_model import forget_recoverable_source
    from app.services.personal_reflection import withdraw_projections

    result = await erase_source_claim_fragments(session, user_id, [source])
    if not result["claim_ids"]:
        return result
    now = datetime.now(UTC)
    if result["emptied"]:
        await session.execute(
            _update(PersonalFinding)
            .where(
                PersonalFinding.user_id == user_id,
                PersonalFinding.claim_id.in_(result["emptied"]),
            )
            .values(status="withdrawn", claim_id=None, updated_at=now)
        )
        await session.execute(
            _update(PersonalClaim)
            .where(
                PersonalClaim.user_id == user_id,
                PersonalClaim.id.in_(result["emptied"]),
            )
            .values(deleted_at=now)
        )
    # Every touched claim (even one that keeps other live fragments) can appear
    # in frozen tasks/runs; revoke those copies, not only fully emptied claims.
    await forget_recoverable_source(session, user_id, "claim_ids", result["claim_ids"])
    # Downstream projections (advice/plan/review) must re-check for ALL touched.
    await withdraw_projections(session, user_id, result["claim_ids"])
    # R06: a fragment-level source withdrawal can invalidate a plan field that
    # cites the affected Claim; close that copy in the same transaction.
    from app.services import personal_planning as planning

    result["generated_text_redacted"] = await planning.erase_generated_text(
        session, user_id, {"claim": result["claim_ids"]},
    )
    await scope(session, user_id, PERSONAL_CLAIM_DELETION, bump=True)
    await scope(session, user_id, bump=True)
    return result


async def import_proposal_ids(
    session: AsyncSession,
    user_id: str,
    batch_id: str,
    saved_ids: list[str] | None,
) -> list[str]:
    if saved_ids is not None:
        live = set(
            await session.scalars(
                select(PersonalClaim.id).where(
                    PersonalClaim.user_id == user_id,
                    PersonalClaim.deleted_at.is_(None),
                    PersonalClaim.id.in_(saved_ids),
                )
            )
        )
        return [claim_id for claim_id in saved_ids if claim_id in live]
    rows = await session.execute(
        select(PersonalClaim.id, PersonalClaimVersion.source_refs)
        .join(
            PersonalClaimVersion,
            PersonalClaimVersion.claim_id == PersonalClaim.id,
        )
        .where(
            PersonalClaim.user_id == user_id,
            PersonalClaim.deleted_at.is_(None),
            PersonalClaim.subject_key == "self_report.import",
            PersonalClaimVersion.revision == 1,
        )
        .order_by(PersonalClaim.created_at, PersonalClaim.id)
    )
    prefix = f"import:{batch_id}:"
    return [
        claim_id
        for claim_id, refs in rows
        if any(isinstance(ref, str) and ref.startswith(prefix) for ref in refs)
    ]


async def _withdraw_claims(
    session: AsyncSession,
    user_id: str,
    claims: list[PersonalClaim],
) -> None:
    from app.services.personal_model import forget_recoverable_source
    from app.services.personal_reflection import withdraw_projections

    if not claims:
        return
    ids = {claim.id for claim in claims}
    deleted_at = datetime.now(UTC)
    for claim in claims:
        claim.deleted_at = deleted_at
    from sqlalchemy import update

    from app.models.personal_finding import PersonalFinding

    await session.execute(
        update(PersonalFinding)
        .where(
            PersonalFinding.user_id == user_id,
            PersonalFinding.claim_id.in_(ids),
        )
        .values(status="withdrawn", claim_id=None, updated_at=datetime.now(UTC))
    )
    await session.execute(
        delete(PersonalClaimVersion).where(
            PersonalClaimVersion.user_id == user_id,
            PersonalClaimVersion.claim_id.in_(ids),
        )
    )
    await withdraw_projections(session, user_id, ids)
    from app.services import personal_dependency as dependency
    from app.services import personal_planning as planning

    for claim_id in sorted(ids):
        await dependency.invalidate(session, user_id, "claim", claim_id, "陈述已删除")
    await planning.erase_generated_text(
        session, user_id, {"claim": sorted(ids)},
    )
    await forget_recoverable_source(session, user_id, "claim_ids", ids)
    await scope(session, user_id, PERSONAL_CLAIM_DELETION, bump=True)
    await scope(session, user_id, bump=True)
    from app.runtime.epochs import bump_epoch

    await bump_epoch(session)


async def spec_view(session: AsyncSession, user_id: str, today: date | None = None) -> SpecRead:
    confirmed = [
        item
        for item in await list_claims(session, user_id, today)
        if item.approval_status == "confirmed"
    ]
    unknown = [item for item in confirmed if item.valid_from is None]
    refs = {ref for item in confirmed for ref in item.source_refs}
    return SpecRead(
        generated_at=datetime.now(UTC),
        confirmed=sorted(confirmed, key=lambda item: (item.subject_key, item.id)),
        unknown_start=sorted(unknown, key=lambda item: (item.subject_key, item.id)),
        source_count=len(refs),
    )


async def context_view(
    session: AsyncSession,
    user_id: str,
    purpose: str,
    valid_at: date | None,
    known_at: datetime | None,
    budget_chars: int | None = None,
    cursor: str | None = None,
    *,
    strict_history: bool = False,
) -> ContextRead:
    if purpose not in PURPOSE_SCOPES:
        raise ClaimError("未知的用途，无法生成受控上下文")
    if budget_chars is not None and not 200 <= budget_chars <= 20_000:
        raise ClaimError("上下文预算需在 200 到 20000 字符之间")
    selected_date = valid_at or date.today()
    selected_time = _utc(known_at) if known_at else datetime.now(UTC)
    items = await _versions(session, user_id)
    matched = _matching(items, selected_date, selected_time, strict_history=strict_history)
    claims: list[ClaimRead] = []
    excluded = len({row.id for row, _ in items}) - len(matched)
    for row, version in matched:
        if version.approval_status != "confirmed" or not allows_purpose(row, purpose):
            excluded += 1
            continue
        # B07：_matching 已按 (valid_at, known_at) 正确筛选有限期记录，
        # 不再二次排除所有带 valid_to 的值，否则历史时点查询会丢失有效事实。
        claims.append(for_context(_view(row, version)))
    claims.sort(key=lambda item: (item.subject_key, item.id))
    # The query and the visible revisions are fenced independently. New current-day
    # matches or withdrawals require restarting pagination even with the same filters.
    query_fingerprint = hashlib.sha256(
        json.dumps(
            [
                user_id,
                purpose,
                selected_date.isoformat(),
                _utc(known_at).isoformat() if known_at else None,
                budget_chars,
                POLICY_VERSION,
            ]
        ).encode()
    ).hexdigest()
    snapshot = hashlib.sha256(
        json.dumps([(item.id, item.revision) for item in claims]).encode()
    ).hexdigest()

    def _encode_cursor(claim_id: str) -> str:
        return base64.urlsafe_b64encode(
            f"{query_fingerprint}|{snapshot}|{claim_id}".encode()
        ).decode("ascii")

    start = 0
    if cursor:
        try:
            prefix, generation, claim_id = base64.urlsafe_b64decode(cursor).decode().split("|")
        except (ValueError, UnicodeError) as exc:
            raise ClaimError("上下文游标与当前用途不匹配") from exc
        if prefix != query_fingerprint:
            raise ClaimError("上下文游标与当前用途不匹配")
        if generation != snapshot:
            raise ClaimError("上下文资料已变化，请重新读取第一页")
        ids = [item.id for item in claims]
        if claim_id not in ids:
            raise ClaimError("上下文游标与当前用途不匹配")
        start = ids.index(claim_id) + 1
    page = claims[start:]
    truncated = False
    next_cursor = None
    partial_ids: list[str] = []
    if budget_chars is not None:
        selected: list[ClaimRead] = []
        used = 0
        for item in page:
            cost = len(item.excerpt) + len(str(item.value)) + 160
            if not selected and cost > budget_chars:
                # B09：首条记录本身超限，转为带来源的安全摘要。
                allowance = max(20, budget_chars - 200)
                summary = item.excerpt[:allowance]
                selected.append(
                    item.model_copy(
                        update={
                            "value": {},
                            "excerpt": f"内容超出预算，仅显示摘要：{summary}",
                        }
                    )
                )
                partial_ids.append(item.id)
                used = len(selected[-1].excerpt) + 2 + 160
                continue
            if selected and used + cost > budget_chars:
                break
            selected.append(item)
            used += cost
        if not selected and page:
            # B09：首条记录本身超过预算时不能整条塞入，改为仅返回带来源的
            # 安全摘要；原值不进入低预算上下文，需用户授权局部读取。
            first = page[0]
            allowance = max(40, budget_chars - 160)
            summary = first.excerpt[:allowance]
            selected = [
                first.model_copy(
                    update={
                        "value": {},
                        "excerpt": f"内容超出上下文预算，仅显示摘要：{summary}",
                    }
                )
            ]
            partial_ids.append(first.id)
        page = selected
        truncated = start + len(selected) < len(claims) or bool(partial_ids)
        next_cursor = (
            _encode_cursor(selected[-1].id) if start + len(selected) < len(claims) else None
        )

    # B08：只有单值主体键按 subject_key 保留最新确认版本；多值键的全部条目
    # 都要保留。被压缩的旧版本仍记入 manifest，引用与历史不丢失。
    latest: dict[str, ClaimRead] = {}
    for item in page:
        if _cardinality(item.subject_key) != "single":
            continue
        current = latest.get(item.subject_key)
        if current is None or item.known_from > current.known_from:
            latest[item.subject_key] = item
    visible = [
        item
        for item in page
        if _cardinality(item.subject_key) != "single" or latest[item.subject_key] is item
    ]
    compressed_ids = [item.id for item in page if item not in visible]
    return ContextRead(
        purpose=purpose,
        valid_at=selected_date,
        known_at=selected_time,
        policy_version=POLICY_VERSION,
        claims=visible,
        excluded_count=excluded,
        budget_chars=budget_chars,
        cursor=next_cursor,
        truncated=truncated,
        manifest={
            "policy_version": POLICY_VERSION,
            "purpose": purpose,
            "claim_ids": [item.id for item in visible],
            "compressed_claim_ids": compressed_ids,
            "partial_claim_ids": partial_ids,
            "source_refs": sorted({ref for item in page for ref in item.source_refs}),
            "privacy_scopes": sorted({item.privacy_scope for item in visible}),
            "total_matched": len(claims),
        },
    )


async def export_profile_data(session: AsyncSession, user_id: str) -> dict[str, object]:
    from app.models.personal_profile import PersonalImportBatch, PersonalImportMessage

    items = await _versions(session, user_id)
    batches = (
        (
            await session.execute(
                select(PersonalImportBatch).where(PersonalImportBatch.user_id == user_id)
            )
        )
        .scalars()
        .all()
    )
    messages = (
        (
            await session.execute(
                select(PersonalImportMessage).where(PersonalImportMessage.user_id == user_id)
            )
        )
        .scalars()
        .all()
    )
    return {
        "claims": [_view(row, version).model_dump(mode="json") for row, version in items],
        "import_batches": [
            {
                "id": row.id,
                "filename": row.filename,
                "source_hash": row.source_hash,
                "summary": row.summary,
                "created_at": _utc(row.created_at).isoformat(),
                "deleted_at": _utc(row.deleted_at).isoformat() if row.deleted_at else None,
            }
            for row in batches
        ],
        "import_messages": [
            {
                "id": row.id,
                "batch_id": row.batch_id,
                "identity": row.identity,
                "role": row.role,
                "branch": row.branch,
                "content": row.content,
                "occurred_at": _utc(row.occurred_at).isoformat() if row.occurred_at else None,
            }
            for row in messages
        ],
    }


async def purge_claims(session: AsyncSession, user_id: str) -> None:
    owner = select(PersonalClaim.id).where(PersonalClaim.user_id == user_id)
    await session.execute(
        delete(PersonalClaimVersion).where(PersonalClaimVersion.claim_id.in_(owner))
    )
    await session.execute(delete(PersonalClaim).where(PersonalClaim.user_id == user_id))


async def upsert_from_finding(
    session: AsyncSession,
    user_id: str,
    *,
    finding_id: str,
    statement: str,
    subject_key: str,
    kind: str,
    source_refs: list[str],
    privacy_scope: str = "personal",
    allowed_purposes: list[str] | None = None,
    date_precision: str = "unknown",
    valid_from: date | None = None,
    valid_to: date | None = None,
    claim_id: str | None = None,
    expected_entity_revision: int | None = None,
    provenance: str = "model_derived",
) -> tuple[str, list[int], int]:
    """M1: revise or create the authoritative Claim for a confirmed Finding.

    CAS happens BEFORE any write: when ``expected_entity_revision`` is supplied,
    a stale entity revision aborts the transaction before a version or fragment
    is touched. The double-time split reuses ``_preserved_intervals`` (the same
    verified algorithm as ``_supersede``) so partially covered historical periods
    are kept, never silently dropped.

    Returns ``(claim_id, [fragment_revisions], new_entity_revision)``.
    """
    await check_write_scope(session, user_id)
    if not subject_key or len(subject_key) > 120:
        raise ClaimError("主体键无效")
    cardinality = _cardinality(subject_key)
    use = ClaimUse(privacy_scope=privacy_scope, allowed_purposes=allowed_purposes)  # type: ignore[arg-type]
    now = datetime.now(UTC)
    if valid_from and valid_to and valid_from >= valid_to:
        raise ClaimError("有效区间顺序错误")

    row = None
    if claim_id:
        row = await session.scalar(
            select(PersonalClaim).where(
                PersonalClaim.id == claim_id,
                PersonalClaim.user_id == user_id,
                PersonalClaim.deleted_at.is_(None),
            )
        )
        if row is None:
            raise ClaimError("原档案陈述不可用，请重新核对")
        # CAS before any mutation. The caller must read the entity revision from
        # a locked row and pass it here; a mismatch means another window won.
        if expected_entity_revision is not None and row.revision != expected_entity_revision:
            raise ClaimError("档案陈述已在其他窗口更新，请重新核对")

    if row is None:
        row = PersonalClaim(
            id=str(uuid4()), user_id=user_id, request_key=str(uuid4()),
            subject_key=subject_key, kind=kind, privacy_scope=use.privacy_scope,
            allowed_purposes=use.allowed_purposes, revision=1, created_at=now,
        )
        session.add(row)
        await session.flush()
        revision = 1
        session.add(PersonalClaimVersion(
            claim_id=row.id, revision=revision, user_id=user_id,
            subject_key=subject_key, value={"text": statement},
            valid_from=valid_from, valid_to=valid_to, date_precision=date_precision,
            known_from=now, known_to=None, recorded_at=now,
            approval_status="confirmed", source_refs=source_refs, supersedes_id=None,
            context_excerpt=statement[:400], provenance=provenance,
        ))
        row.revision = revision
        return row.id, [revision], revision

    # Re-confirming: close only overlapping current fragments, preserving the
    # remaining before/after intervals via the shared double-time algorithm.
    fragments = list((await session.execute(
        select(PersonalClaimVersion).where(
            PersonalClaimVersion.claim_id == row.id,
            PersonalClaimVersion.known_to.is_(None),
        )
    )).scalars().all())
    latest = await session.scalar(
        select(PersonalClaimVersion.revision)
        .where(PersonalClaimVersion.claim_id == row.id)
        .order_by(PersonalClaimVersion.revision.desc())
        .limit(1)
    )
    revision = max(row.revision, latest or 0)
    # Each entry: (from, to, value, refs, excerpt, precision, is_new, src_rev).
    # ``src_rev`` is the OLD fragment version a preserved piece came from
    # (None for the new authoritative fragment). Preserved pieces inherit that
    # fragment's legal input edges; the new piece is bound by the caller.
    new_fragments: list[tuple] = []
    for fragment in fragments:
        if cardinality == "single":
            overlaps, preserved = True, []
        else:
            overlaps = _overlaps(fragment.valid_from, fragment.valid_to, valid_from, valid_to)
            preserved = (
                _preserved_intervals(
                    fragment.valid_from, fragment.valid_to, valid_from, valid_to
                ) if overlaps else []
            )
        if not overlaps:
            continue
        fragment.known_to = now
        for frm, to in preserved:
            new_fragments.append(
                (frm, to, fragment.value, fragment.source_refs,
                 fragment.context_excerpt, fragment.date_precision, False,
                 fragment.revision, fragment.provenance)
            )
    # The new (authoritative) fragment for this confirmation.
    new_fragments.append(
        (valid_from, valid_to, {"text": statement}, source_refs,
         statement[:400], date_precision, True, None, provenance)
    )
    revisions: list[int] = []
    from app.services import personal_dependency as _dependency

    for frm, to, value, refs, excerpt, precision, is_new, src_revision, prov in new_fragments:
        revision += 1
        revisions.append(revision)
        session.add(PersonalClaimVersion(
            claim_id=row.id, revision=revision, user_id=user_id,
            subject_key=subject_key, value=value,
            valid_from=frm, valid_to=to, date_precision=precision,
            known_from=now, known_to=None, recorded_at=now,
            approval_status="confirmed", source_refs=refs,
            supersedes_id=row.id, context_excerpt=excerpt, provenance=prov,
        ))
        if not is_new and src_revision is not None:
            # K04: a preserved fragment must keep the exact legal inputs of the
            # version it was split from; otherwise a partial re-confirmation
            # silently ungrounds the retained history.
            await _dependency.clone_edges(
                session, user_id, "claim", row.id, src_revision, revision,
            )
    row.revision = revision
    row.privacy_scope = use.privacy_scope
    row.allowed_purposes = use.allowed_purposes
    await scope(session, user_id, bump=True)
    return row.id, revisions, revision
