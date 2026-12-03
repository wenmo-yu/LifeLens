import hashlib
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import and_, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.models.personal_week import PersonalWeekVersion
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


async def list_records(
    session: AsyncSession,
    user_id: str,
    limit: int,
    offset: int,
) -> list[RecordRead]:
    query = (
        owned_records(user_id)
        .add_columns(PersonalRecordVersion)
        .join(
            PersonalRecordVersion,
            and_(
                PersonalRecordVersion.record_id == PersonalRecord.id,
                PersonalRecordVersion.revision == PersonalRecord.revision,
            ),
        )
        .order_by(PersonalRecord.recorded_at.desc(), PersonalRecord.id.desc())
    )
    return [
        record_view(*result) for result in await session.execute(query.limit(limit).offset(offset))
    ]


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
    if current.body == payload.body and current.event_date == payload.event_date:
        return current
    row.revision += 1
    version = PersonalRecordVersion(
        record_id=row.id,
        revision=row.revision,
        body=payload.body,
        event_date=payload.event_date,
    )
    session.add(version)
    return record_view(row, version)


async def forget_record(
    session: AsyncSession,
    user_id: str,
    record_id: str,
    revision: int,
) -> None:
    from app.services.personal_model import forget_recoverable_source
    from app.services.personal_profile import withdraw_source_claims
    from app.services.personal_reflection import withdraw_migration_record

    row = await _current_for_write(session, user_id, record_id, revision)
    row.deleted_at = datetime.now(UTC)
    row.request_hash = None
    related = await session.execute(select(
        PersonalWeekVersion, PersonalRecordVersion.body,
    ).join(PersonalRecordVersion, (
        PersonalWeekVersion.source_record_id == PersonalRecordVersion.record_id
    ) & (
        PersonalWeekVersion.source_record_revision == PersonalRecordVersion.revision
    )).where(
        PersonalWeekVersion.user_id == user_id,
        PersonalWeekVersion.source_record_id == record_id,
    ))
    for week_version, _body in related:
        # S11：来源关系已经由 source_record_id/revision 明确记录，不能再用
        # 标题或目标正文的字符串包含去猜依赖，否则同义改写和无关记录都会误删。
        if week_version.goal:
            week_version.goal = f"{week_version.goal}（来源已撤回，请复核）"
        week_version.actions = [
            {
                **action,
                "title": (
                    f"{action['title']}（来源已撤回，请复核）"
                    if action.get("title") else action.get("title")
                ),
            }
            for action in week_version.actions
        ]
    await session.execute(update(PersonalWeekVersion).where(
        PersonalWeekVersion.user_id == user_id,
        PersonalWeekVersion.source_record_id == record_id,
    ).values(source_record_id=None, source_record_revision=None))
    await session.execute(
        delete(PersonalRecordVersion).where(
            PersonalRecordVersion.record_id == record_id,
        )
    )
    await withdraw_source_claims(session, user_id, f"record:{record_id}")
    await withdraw_migration_record(session, user_id, record_id, row.request_key)
    await forget_recoverable_source(session, user_id, "record_ids", record_id)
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
