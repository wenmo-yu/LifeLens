"""Resumable personal interview sessions.

The interview is a draft workspace: skipping is explicit, answers survive pause
and resume, and nothing here creates a claim, record or career fact.
"""

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_interview import PersonalInterview
from app.runtime.store import check_write_scope
from app.schemas.personal_interview import (
    InterviewAnswerInput,
    InterviewInput,
    InterviewQuestionRead,
    InterviewRead,
    InterviewStatusInput,
)

_ALLOWED = {
    "active": {"paused", "completed"},
    "paused": {"active", "completed"},
}


class InterviewConflict(ValueError):
    """The interview changed, or the requested transition is not allowed."""


def _now() -> datetime:
    return datetime.now(UTC)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _question_id(request_key: str, index: int) -> str:
    return str(uuid5(NAMESPACE_URL, f"lifelens:interview:{request_key}:{index}"))


def _view(row: PersonalInterview) -> InterviewRead:
    answers = row.answers or {}
    questions = [
        InterviewQuestionRead(
            id=item["id"],
            prompt=item["prompt"],
            answer=(answers.get(item["id"]) or {}).get("answer"),
            skipped=bool((answers.get(item["id"]) or {}).get("skipped", False)),
            answered_at=(
                datetime.fromisoformat((answers.get(item["id"]) or {})["answered_at"])
                if answers.get(item["id"], {}).get("answered_at") else None
            ),
        )
        for item in row.questions
    ]
    answered = sum(1 for item in questions if item.answer)
    skipped = sum(1 for item in questions if item.skipped)
    return InterviewRead(
        id=row.id,
        topic=row.topic,
        status=row.status,
        revision=row.revision,
        questions=questions,
        answered_count=answered,
        skipped_count=skipped,
        remaining_count=len(questions) - answered - skipped,
        created_at=_utc(row.created_at),
        updated_at=_utc(row.updated_at),
    )


async def _owned(db: AsyncSession, user_id: str, interview_id: str) -> PersonalInterview:
    row = await db.get(PersonalInterview, interview_id)
    if row is None or row.user_id != user_id or row.deleted_at is not None:
        raise LookupError("找不到该访谈")
    return row


async def create_interview(
    db: AsyncSession, user_id: str, data: InterviewInput,
) -> InterviewRead:
    await check_write_scope(db, user_id)
    key = str(data.request_key)
    existing = await db.scalar(
        select(PersonalInterview).where(
            PersonalInterview.user_id == user_id,
            PersonalInterview.request_key == key,
        )
    )
    if existing is not None:
        if existing.deleted_at is not None:
            raise InterviewConflict("该访谈已删除")
        if (
            existing.topic != data.topic
            or [item["prompt"] for item in existing.questions if item.get("origin") != "model"]
            != data.questions
        ):
            raise InterviewConflict("本次创建请求已用于其他访谈")
        return _view(existing)
    moment = _now()
    row = PersonalInterview(
        id=str(uuid4()),
        user_id=user_id,
        request_key=key,
        topic=data.topic,
        status="active",
        questions=[
            {"id": _question_id(key, index), "prompt": prompt}
            for index, prompt in enumerate(data.questions)
        ],
        answers={},
        revision=1,
        created_at=moment,
        updated_at=moment,
    )
    db.add(row)
    await db.flush()
    return _view(row)


async def list_interviews(db: AsyncSession, user_id: str) -> list[InterviewRead]:
    rows = await db.scalars(
        select(PersonalInterview).where(
            PersonalInterview.user_id == user_id,
            PersonalInterview.deleted_at.is_(None),
        ).order_by(PersonalInterview.updated_at.desc(), PersonalInterview.id.desc())
    )
    return [_view(row) for row in rows]


async def read_interview(db: AsyncSession, user_id: str, interview_id: str) -> InterviewRead:
    return _view(await _owned(db, user_id, interview_id))


async def answer_question(
    db: AsyncSession,
    user_id: str,
    interview_id: str,
    data: InterviewAnswerInput,
) -> InterviewRead:
    from app.services.personal_model import mark_source_stale
    from app.services.personal_profile import flag_source_claims

    await check_write_scope(db, user_id)
    row = await _owned(db, user_id, interview_id)
    answers = dict(row.answers or {})
    key = str(data.request_key)
    answer = "" if data.skipped else data.answer
    for question_id, previous in answers.items():
        if previous.get("request_key") == key:
            if (question_id, previous.get("answer"), previous.get("skipped")) == (
                data.question_id, answer, data.skipped,
            ):
                return _view(row)
            raise InterviewConflict("本次保存请求已用于其他答案")
    if row.status == "paused":
        raise InterviewConflict("请先恢复访谈再编辑答案")
    if row.status == "completed":
        raise InterviewConflict("已完成的访谈不能继续修改")
    if row.revision != data.revision:
        raise InterviewConflict("访谈已更新，请重新读取后再提交")
    if not any(item["id"] == data.question_id for item in row.questions):
        raise InterviewConflict("访谈中没有这个问题")
    if not data.skipped and not data.answer:
        raise InterviewConflict("请填写答案，或明确选择跳过")

    previous = answers.get(data.question_id, {})
    if previous.get("answer") and previous["answer"] != answer:
        # S10：这是答案修正，不是隐私撤回。把派生陈述转为待复核，并标记模型
        # 成果的来源已过期；已独立确认的目标、决策和职业条目继续保留。
        await flag_source_claims(db, user_id, f"interview:{row.id}:{data.question_id}")
        await mark_source_stale(
            db, user_id, row.id, ("interview_extract",), source_item=data.question_id,
        )
        await check_write_scope(db, user_id, bump=True)
    answers[data.question_id] = {
        "answer": answer,
        "skipped": data.skipped,
        "request_key": key,
        "answered_at": _now().isoformat(),
        # Per-answer version, maintained by this service and used by canonical
        # interview_answer source refs to detect stale evidence.
        "revision": int(previous.get("revision", 0)) + 1,
    }
    row.answers = answers
    row.revision += 1
    row.updated_at = _now()
    await db.flush()
    return _view(row)


async def set_status(
    db: AsyncSession,
    user_id: str,
    interview_id: str,
    data: InterviewStatusInput,
) -> InterviewRead:
    await check_write_scope(db, user_id)
    row = await _owned(db, user_id, interview_id)
    if row.revision != data.revision:
        raise InterviewConflict("访谈已更新，请重新读取后再提交")
    if data.status not in _ALLOWED.get(row.status, set()):
        raise InterviewConflict(f"不能从 {row.status} 切换到 {data.status}")
    row.status = data.status
    row.revision += 1
    row.updated_at = _now()
    await db.flush()
    return _view(row)


async def forget_interview(
    db: AsyncSession, user_id: str, interview_id: str, revision: int,
) -> None:
    from app.services.personal_model import forget_source
    from app.services.personal_profile import withdraw_source_claims

    await check_write_scope(db, user_id)
    row = await _owned(db, user_id, interview_id)
    if row.revision != revision:
        raise InterviewConflict("访谈已更新，请重新读取后再删除")
    answer_sources = [
        f"{interview_id}:{question_id}" for question_id in dict.fromkeys([
            *list((row.answers or {}).keys()),
            *[item["id"] for item in row.questions],
        ])
    ]
    row.deleted_at = row.updated_at = _now()
    row.topic = ""
    row.questions = []
    row.answers = {}
    await forget_source(db, user_id, interview_id, ("interview_followup", "interview_extract"))
    await withdraw_source_claims(db, user_id, f"interview:{interview_id}")
    from app.services.intelligence import findings as finding_service

    await finding_service.invalidate_sources(
        db, user_id, "interview_answer", answer_sources, "interview_withdrawn",
    )


async def append_followup(
    db: AsyncSession, user_id: str, interview_id: str, revision: int, question_id: str,
    prompt: str,
) -> InterviewRead:
    row = await _owned(db, user_id, interview_id)
    if row.status != "active" or row.revision != revision or len(row.questions) >= 20:
        raise InterviewConflict("访谈已变化，请重新生成追问")
    if any(item["prompt"] == prompt for item in row.questions):
        raise InterviewConflict("访谈已包含这道问题")
    row.questions = [*row.questions, {"id": question_id, "prompt": prompt, "origin": "model"}]
    row.revision += 1
    row.updated_at = _now()
    await db.flush()
    return _view(row)


async def export_interview_data(db: AsyncSession, user_id: str) -> list[dict]:
    rows = await db.scalars(
        select(PersonalInterview).where(
            PersonalInterview.user_id == user_id, PersonalInterview.deleted_at.is_(None),
        )
    )
    return [
        {
            column.name: (
                _utc(value).isoformat() if isinstance(value, datetime) else value
            )
            for column in PersonalInterview.__table__.columns
            for value in [getattr(row, column.name)]
        }
        for row in rows
    ]


async def purge_interviews(db: AsyncSession, user_id: str) -> None:
    await db.execute(delete(PersonalInterview).where(PersonalInterview.user_id == user_id))
