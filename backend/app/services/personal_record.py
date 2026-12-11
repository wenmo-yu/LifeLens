import hashlib
from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import and_, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.models.personal_week import PersonalWeek, PersonalWeekVersion
from app.runtime.store import check_write_scope, scope
from app.schemas.personal_record import RecordInput, RecordRead, RecordUpdate

PERSONAL_RECORD_DELETION = "personal-record-deletion"


class RecordConflict(ValueError):
    pass


def record_view(row: PersonalRecord, version: PersonalRecordVersion) -> RecordRead:
    return RecordRead(
        id=row.id,
        body=version.body,
        event_date=version.event_date,
        recorded_at=row.recorded_at.astimezone(UTC)
        if row.recorded_at.tzinfo
        else (row.recorded_at.replace(tzinfo=UTC)),
        revision=version.revision,
        source_note=version.source_note,
        material_subject=version.material_subject,
    )


def owned_records(user_id: str):
    return select(PersonalRecord).where(
        PersonalRecord.user_id == user_id,
        PersonalRecord.deleted_at.is_(None),
    )


async def read_record(
    session: AsyncSession,
    user_id: str,
    record_id: str,
    revision: int | None = None,
) -> RecordRead:
    query = (
        owned_records(user_id)
        .add_columns(PersonalRecordVersion)
        .join(
            PersonalRecordVersion,
            and_(
                PersonalRecordVersion.record_id == PersonalRecord.id,
                PersonalRecordVersion.revision
                == (PersonalRecord.revision if revision is None else revision),
            ),
        )
        .where(PersonalRecord.id == record_id)
    )
    result = (await session.execute(query)).one_or_none()
    if result is None:
        raise LookupError("找不到这条记录")
    return record_view(*result)


def _current_records(user_id: str):
    return (
        owned_records(user_id)
        .add_columns(PersonalRecordVersion)
        .join(
            PersonalRecordVersion,
            and_(
                PersonalRecordVersion.record_id == PersonalRecord.id,
                PersonalRecordVersion.revision == PersonalRecord.revision,
            ),
        )
    )


def _record_order(query):
    return query.order_by(PersonalRecord.recorded_at.desc(), PersonalRecord.id.desc())


async def list_records(
    session: AsyncSession, user_id: str, limit: int, offset: int,
) -> list[RecordRead]:
    query = _record_order(_current_records(user_id))
    return [
        record_view(*result) for result in await session.execute(query.limit(limit).offset(offset))
    ]


async def search_records(
    session: AsyncSession, user_id: str, query: str, offset: int, limit: int, *,
    since: date | None = None, until: date | None = None,
    ids: list[str] | None = None, excluded: set[str] | None = None,
) -> tuple[list[RecordRead], int]:
    statement = _current_records(user_id)
    if ids is not None:
        statement = statement.where(PersonalRecord.id.in_(ids))
    if excluded:
        statement = statement.where(PersonalRecord.id.not_in(excluded))
    if query and query not in "个人记录":
        statement = statement.where(PersonalRecordVersion.body.icontains(query, autoescape=True))
    event_day = func.coalesce(
        PersonalRecordVersion.event_date, func.date(PersonalRecord.recorded_at),
    )
    if since is not None:
        statement = statement.where(event_day >= since)
    if until is not None:
        statement = statement.where(event_day <= until)
    total = await session.scalar(
        statement.with_only_columns(func.count(PersonalRecord.id), maintain_column_froms=True),
    ) or 0
    if offset >= total or limit <= 0:
        return [], total
    rows = await session.execute(_record_order(statement).offset(offset).limit(limit))
    return [record_view(*row) for row in rows], total


async def create_record(
    session: AsyncSession,
    user_id: str,
    key: str,
    payload: RecordInput,
) -> RecordRead:
    await check_write_scope(session, user_id)
    digest = hashlib.sha256(payload.model_dump_json().encode()).hexdigest()
    row = await session.scalar(
        select(PersonalRecord).where(
            PersonalRecord.user_id == user_id,
            PersonalRecord.request_key == key,
        )
    )
    if row is not None:
        if row.deleted_at is not None:
            raise LookupError("找不到这条记录")
        if row.request_hash != digest:
            raise RecordConflict("本次保存请求已用于其他内容")
        return await read_record(session, user_id, row.id, 1)

    row = PersonalRecord(
        id=str(uuid4()),
        user_id=user_id,
        request_key=key,
        request_hash=digest,
        recorded_at=datetime.now(UTC),
        revision=1,
    )
    session.add(row)
    await session.flush()
    version = PersonalRecordVersion(
        record_id=row.id,
        revision=1,
        body=payload.body,
        event_date=payload.event_date,
        source_note=payload.source_note,
        material_subject=payload.material_subject,
    )
    session.add(version)
    return record_view(row, version)


async def _current_for_write(
    session: AsyncSession,
    user_id: str,
    record_id: str,
    revision: int,
) -> PersonalRecord:
    await check_write_scope(session, user_id)
    row = await session.scalar(owned_records(user_id).where(PersonalRecord.id == record_id))
    if row is None:
        raise LookupError("找不到这条记录")
    if row.revision != revision:
        raise RecordConflict("记录已在其他窗口修改，请重新读取后再提交")
    return row


async def edit_record(
    session: AsyncSession,
    user_id: str,
    record_id: str,
    payload: RecordUpdate,
) -> RecordRead:
    row = await _current_for_write(session, user_id, record_id, payload.revision)
    current = await read_record(session, user_id, record_id)
    if (
        current.body == payload.body and current.event_date == payload.event_date
        and current.source_note == payload.source_note
        and current.material_subject == payload.material_subject
        and not payload.correction
    ):
        return current
    if payload.correction:
        # B403/A1：事实纠正与补写表达不同。统一 source-change 契约在原事务内
        # 把当前 Claim/Finding/依赖/ModelTask 回执转待复核；隐私删除仍走
        # forget_record 的强清理。主体变化属于 reclassify（权限/主体重核）。
        from app.services.intelligence.source_changes import SourceChange, propagate

        change_kind = (
            "reclassify" if current.material_subject != payload.material_subject else "correct"
        )
        await propagate(session, SourceChange(
            owner=user_id, kind="record", source_id=record_id,
            change_kind=change_kind,
            old_version=str(current.revision), new_version=str(payload.revision),
            refs=(f"record:{record_id}:{current.revision}",),
            reason="记录已纠正" if change_kind == "correct" else "记录主体已变更",
        ))
        await check_write_scope(session, user_id, bump=True)
    row.revision += 1
    version = PersonalRecordVersion(
        record_id=row.id,
        revision=row.revision,
        body=payload.body,
        event_date=payload.event_date,
        source_note=payload.source_note,
        material_subject=payload.material_subject,
    )
    session.add(version)
    return record_view(row, version)


async def forget_record(
    session: AsyncSession,
    user_id: str,
    record_id: str,
    revision: int,
) -> None:
    from app.services.personal_reflection import withdraw_migration_record

    row = await _current_for_write(session, user_id, record_id, revision)
    row.deleted_at = datetime.now(UTC)
    row.request_hash = None
    related = await session.scalars(select(PersonalWeekVersion).where(
        PersonalWeekVersion.user_id == user_id,
        PersonalWeekVersion.source_record_id == record_id,
    ))
    affected_weeks = set()
    for week_version in related:
        affected_weeks.add(week_version.week_start)
        # A week-level legacy reference does not distinguish which text came from its
        # source. Scrub that version's text and retain the ledger's action IDs and minutes.
        week_version.goal = "来源已撤回，请重新确认周目标"
        week_version.actions = [
            {**action, "title": "来源已撤回，请重新确认行动"}
            for action in week_version.actions
        ]
        week_version.source_record_id = week_version.source_record_revision = None
    if affected_weeks:
        await session.execute(update(PersonalWeek).where(
            PersonalWeek.user_id == user_id, PersonalWeek.week_start.in_(affected_weeks),
        ).values(revision=PersonalWeek.revision + 1))
    await session.execute(
        delete(PersonalRecordVersion).where(
            PersonalRecordVersion.record_id == record_id,
        )
    )
    # A1/A4 erase：统一契约在原事务内清理 Claim/Finding/依赖/ModelTask 副本与
    # 可回灌正文；真实账本（周投入分钟与行动 ID）由上面的 scrub 单独保留。
    from app.services.intelligence.source_changes import SourceChange, propagate

    await propagate(session, SourceChange(
        owner=user_id, kind="record", source_id=record_id, change_kind="erase",
        old_version=str(revision),
        refs=(f"record:{record_id}:{revision}",),
        reason="记录已隐私撤回",
    ))
    await withdraw_migration_record(session, user_id, record_id, row.request_key)
    await scope(session, user_id, PERSONAL_RECORD_DELETION, bump=True)


async def export_record_history(session: AsyncSession, user_id: str) -> list[dict]:
    query = (
        owned_records(user_id)
        .add_columns(PersonalRecordVersion)
        .join(
            PersonalRecordVersion,
            PersonalRecordVersion.record_id == PersonalRecord.id,
        )
        .order_by(PersonalRecord.recorded_at, PersonalRecord.id, PersonalRecordVersion.revision)
    )
    return [record_view(*result).model_dump(mode="json") for result in await session.execute(query)]


async def purge_records(session: AsyncSession, user_id: str) -> None:
    owner = select(PersonalRecord.id).where(PersonalRecord.user_id == user_id)
    await session.execute(
        delete(PersonalRecordVersion).where(
            PersonalRecordVersion.record_id.in_(owner),
        )
    )
    await session.execute(delete(PersonalRecord).where(PersonalRecord.user_id == user_id))
