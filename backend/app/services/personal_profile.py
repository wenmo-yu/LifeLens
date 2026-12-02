"""Temporal personal claims, personal specification and controlled context."""

from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_profile import PersonalClaim, PersonalClaimVersion
from app.runtime.store import check_write_scope, scope
from app.schemas.personal_profile import ClaimRead, ContextRead, SpecRead

PERSONAL_CLAIM_DELETION = "personal-claim-deletion"
POLICY_VERSION = "s2-context-1"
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
        excerpt=version.context_excerpt,
    )


def _as_dict(payload: object) -> dict[str, object]:
    if hasattr(payload, "model_dump"):
        return payload.model_dump(mode="json")  # type: ignore[union-attr]
    if isinstance(payload, dict):
        return payload
    raise ClaimError("陈述内容格式无效")


async def create_claim(
    session: AsyncSession,
    user_id: str,
    payload: object,
    *,
    approved: bool = False,
    request_key: str | None = None,
) -> ClaimRead:
    data = _as_dict(payload)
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
            versions = (await session.execute(
                select(PersonalClaimVersion).where(
                    PersonalClaimVersion.claim_id == existing.id
                ).order_by(PersonalClaimVersion.revision.desc()).limit(1)
            )).scalars().all()
            if versions:
                return _view(existing, versions[0])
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
    now = datetime.now(UTC)
    valid_from = data.get("valid_from")
    valid_to = data.get("valid_to")
    if isinstance(valid_from, str):
        valid_from = date.fromisoformat(valid_from)
    if isinstance(valid_to, str):
        valid_to = date.fromisoformat(valid_to)
    if valid_from and valid_to and valid_from > valid_to:
        raise ClaimError("有效区间顺序错误")
    privacy = data.get("privacy_scope") or "personal"
    if privacy not in PURPOSE_SCOPES["self"]:
        raise ClaimError("隐私范围无效")
    kind = data.get("kind") or "self_report"
    precision = data.get("date_precision") or "unknown"

    if approved and cardinality == "single":
        await _supersede(session, user_id, subject_key, now, valid_from)

    row = PersonalClaim(
        id=str(uuid4()), user_id=user_id,
        request_key=request_key or str(uuid4()),
        subject_key=subject_key, kind=str(kind),
        privacy_scope=str(privacy), revision=1, created_at=now,
    )
    session.add(row)
    version = PersonalClaimVersion(
        claim_id=row.id, revision=1, user_id=user_id, subject_key=subject_key,
        value=value, valid_from=valid_from, valid_to=valid_to,
        date_precision=str(precision), known_from=now, known_to=None,
        recorded_at=now, approval_status="confirmed" if approved else "proposed",
        source_refs=refs, supersedes_id=None,
        context_excerpt=_excerpt(value),
    )
    session.add(version)
    return _view(row, version)


async def _supersede(
    session: AsyncSession,
    user_id: str,
    subject_key: str,
    now: datetime,
    new_valid_from: date | None = None,
) -> None:
    result = await session.execute(
        select(PersonalClaim, PersonalClaimVersion).join(
            PersonalClaimVersion, PersonalClaimVersion.claim_id == PersonalClaim.id
        ).where(
            PersonalClaim.user_id == user_id,
            PersonalClaim.deleted_at.is_(None),
            PersonalClaim.subject_key == subject_key,
            PersonalClaimVersion.approval_status == "confirmed",
            PersonalClaimVersion.known_to.is_(None),
        )
    )
    for claim, version in result.all():
        version.known_to = now
        if not (new_valid_from and version.valid_from and version.valid_from < new_valid_from):
            continue
        # Preserve "what we now know about the earlier period" as a separate
        # knowledge version, without rewriting the old visible value.
        latest = await session.scalar(
            select(PersonalClaimVersion.revision)
            .where(PersonalClaimVersion.claim_id == claim.id)
            .order_by(PersonalClaimVersion.revision.desc())
            .limit(1)
        )
        claim.revision = (latest or 0) + 1
        session.add(PersonalClaimVersion(
            claim_id=claim.id, revision=claim.revision, user_id=user_id,
            subject_key=subject_key, value=version.value,
            valid_from=version.valid_from, valid_to=new_valid_from,
            date_precision=version.date_precision, known_from=now, known_to=None,
            recorded_at=version.recorded_at, approval_status="confirmed",
            source_refs=version.source_refs, supersedes_id=claim.id,
            context_excerpt=version.context_excerpt,
        ))


async def _versions(
    session: AsyncSession, user_id: str,
) -> list[tuple[PersonalClaim, PersonalClaimVersion]]:
    result = await session.execute(
        select(PersonalClaim, PersonalClaimVersion).join(
            PersonalClaimVersion, PersonalClaimVersion.claim_id == PersonalClaim.id
        ).where(
            PersonalClaim.user_id == user_id,
            PersonalClaim.deleted_at.is_(None),
        ).order_by(PersonalClaim.subject_key, PersonalClaim.id, PersonalClaimVersion.revision)
    )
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
        if version.valid_from is not None:
            if version.valid_from > valid_at:
                continue
            if version.valid_to and valid_at >= version.valid_to:
                continue
        elif strict_history:
            continue
        current = matches.get(row.id)
        if current is None or version.revision > current[1].revision:
            matches[row.id] = (row, version)
    return list(matches.values())


async def list_claims(
    session: AsyncSession,
    user_id: str,
    valid_at: date | None = None,
    known_at: datetime | None = None,
    *,
    strict_history: bool = False,
) -> list[ClaimRead]:
    valid_at = valid_at or date.today()
    known_at = _utc(known_at) if known_at else datetime.now(UTC)
    items = await _versions(session, user_id)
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
        selected = (await session.execute(
            query.order_by(PersonalClaimVersion.revision.desc()).limit(1)
        )).scalars().first()
    else:
        selected = (await session.execute(
            query.where(PersonalClaimVersion.revision == revision)
        )).scalars().first()
    if selected is None:
        raise LookupError("找不到该陈述版本")
    return _view(row, selected)


async def decide_claim(
    session: AsyncSession,
    user_id: str,
    claim_id: str,
    revision: int,
    decision: str,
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
    current = await session.scalar(
        select(PersonalClaimVersion).where(
            PersonalClaimVersion.claim_id == claim_id,
            PersonalClaimVersion.revision == revision,
        )
    )
    if current is None:
        raise ClaimError("陈述版本不存在")
    latest = await session.scalar(
        select(PersonalClaimVersion.revision)
        .where(PersonalClaimVersion.claim_id == claim_id)
        .order_by(PersonalClaimVersion.revision.desc())
        .limit(1)
    )
    if revision != latest:
        raise ClaimError("陈述已在其他窗口处理，请重新读取")
    now = datetime.now(UTC)
    current.known_to = now
    if decision == "confirm" and _cardinality(row.subject_key) == "single":
        await _supersede(session, user_id, row.subject_key, now, current.valid_from)
    latest_revision = await session.scalar(
        select(PersonalClaimVersion.revision)
        .where(PersonalClaimVersion.claim_id == claim_id)
        .order_by(PersonalClaimVersion.revision.desc())
        .limit(1)
    )
    row.revision = (latest_revision or 0) + 1
    version = PersonalClaimVersion(
        claim_id=row.id, revision=row.revision, user_id=user_id,
        subject_key=row.subject_key, value=current.value,
        valid_from=current.valid_from, valid_to=current.valid_to,
        date_precision=current.date_precision, known_from=now,
        known_to=now if decision == "reject" else None,
        recorded_at=current.recorded_at,
        approval_status="confirmed" if decision == "confirm" else "rejected",
        source_refs=current.source_refs,
        supersedes_id=(
            row.id
            if decision == "confirm" and current.approval_status == "confirmed"
            else None
        ),
        context_excerpt=current.context_excerpt,
    )
    session.add(version)
    return _view(row, version)


async def forget_claim(session: AsyncSession, user_id: str, claim_id: str, revision: int) -> None:
    from app.services.personal_reflection import withdraw_claim_projections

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
    row.deleted_at = datetime.now(UTC)
    await session.execute(
        delete(PersonalClaimVersion).where(PersonalClaimVersion.claim_id == claim_id)
    )
    await withdraw_claim_projections(session, user_id, {claim_id})
    await scope(session, user_id, PERSONAL_CLAIM_DELETION, bump=True)
    await scope(session, user_id, bump=True)


async def spec_view(session: AsyncSession, user_id: str) -> SpecRead:
    items = _latest(await _versions(session, user_id))
    confirmed = [
        _view(row, version) for row, version in items
        if version.approval_status == "confirmed" and version.valid_to is None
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
) -> ContextRead:
    if purpose not in PURPOSE_SCOPES:
        raise ClaimError("未知的用途，无法生成受控上下文")
    if budget_chars is not None and not 200 <= budget_chars <= 20_000:
        raise ClaimError("上下文预算需在 200 到 20000 字符之间")
    selected_date = valid_at or date.today()
    selected_time = _utc(known_at) if known_at else datetime.now(UTC)
    allowed = PURPOSE_SCOPES[purpose]
    items = await _versions(session, user_id)
    matched = _matching(items, selected_date, selected_time)
    claims: list[ClaimRead] = []
    excluded = len({row.id for row, _ in items}) - len(matched)
    for row, version in matched:
        if version.approval_status != "confirmed" or row.privacy_scope not in allowed:
            excluded += 1
            continue
        if version.valid_to is not None:
            excluded += 1
            continue
        claims.append(_view(row, version))
    claims.sort(key=lambda item: (item.subject_key, item.id))
    start = 0
    if cursor:
        ids = [item.id for item in claims]
        if cursor not in ids:
            raise ClaimError("上下文游标与当前用途不匹配")
        start = ids.index(cursor) + 1
    page = claims[start:]
    truncated = False
    next_cursor = None
    if budget_chars is not None:
        selected: list[ClaimRead] = []
        used = 0
        for item in page:
            cost = len(item.excerpt) + len(str(item.value)) + 160
            if selected and used + cost > budget_chars:
                break
            selected.append(item)
            used += cost
        if not selected and page:
            selected = [page[0]]
        page = selected
        truncated = start + len(selected) < len(claims)
        next_cursor = selected[-1].id if truncated else None

    # Same subject keys keep their latest confirmed version; dropped versions
    # stay visible in the manifest so references and history are not lost.
    latest: dict[str, ClaimRead] = {}
    for item in page:
        current = latest.get(item.subject_key)
        if current is None or item.known_from > current.known_from:
            latest[item.subject_key] = item
    visible = [item for item in page if latest[item.subject_key] is item]
    compressed_ids = [item.id for item in page if latest[item.subject_key] is not item]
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
            "source_refs": sorted({ref for item in page for ref in item.source_refs}),
            "privacy_scopes": sorted({item.privacy_scope for item in visible}),
            "total_matched": len(claims),
        },
    )


async def export_profile_data(session: AsyncSession, user_id: str) -> dict[str, object]:
    from app.models.personal_profile import PersonalImportBatch, PersonalImportMessage

    items = await _versions(session, user_id)
    batches = (await session.execute(
        select(PersonalImportBatch).where(PersonalImportBatch.user_id == user_id)
    )).scalars().all()
    messages = (await session.execute(
        select(PersonalImportMessage).where(PersonalImportMessage.user_id == user_id)
    )).scalars().all()
    return {
        "claims": [
            _view(row, version).model_dump(mode="json") for row, version in items
        ],
        "import_batches": [
            {"id": row.id, "filename": row.filename, "source_hash": row.source_hash,
             "summary": row.summary, "created_at": _utc(row.created_at).isoformat(),
             "deleted_at": _utc(row.deleted_at).isoformat() if row.deleted_at else None}
            for row in batches
        ],
        "import_messages": [
            {"id": row.id, "batch_id": row.batch_id, "identity": row.identity,
             "role": row.role, "branch": row.branch, "content": row.content,
             "occurred_at": _utc(row.occurred_at).isoformat() if row.occurred_at else None}
            for row in messages
        ],
    }


async def purge_claims(session: AsyncSession, user_id: str) -> None:
    owner = select(PersonalClaim.id).where(PersonalClaim.user_id == user_id)
    await session.execute(
        delete(PersonalClaimVersion).where(PersonalClaimVersion.claim_id.in_(owner))
    )
    await session.execute(delete(PersonalClaim).where(PersonalClaim.user_id == user_id))
