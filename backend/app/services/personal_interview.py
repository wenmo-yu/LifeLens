"""Resumable personal interview sessions (K26 source contract).

The interview is a draft workspace: skipping is explicit, answers survive pause
and resume, and nothing here creates a claim, record or career fact. Every
question carries an explicit state and, when it came from evidence, the exact
server-computed binding (topic revision, semantic relations, trigger, source
Finding revisions). Answers are versioned and enter the unified Finding
authority through the same transaction that saves them.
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

INTERVIEW_CONTRACT = "k26-interview-v1"

_ALLOWED = {
    "active": {"paused", "completed"},
    "paused": {"active", "completed"},
    # K26: reopening a completed interview is an explicit transition, never an
    # implicit side effect of editing an answer while completed.
    "completed": {"active"},
}


class InterviewConflict(ValueError):
    """The interview changed, or the requested transition is not allowed."""


def _now() -> datetime:
    return datetime.now(UTC)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _question_id(request_key: str, index: int) -> str:
    return str(uuid5(NAMESPACE_URL, f"lifelens:interview:{request_key}:{index}"))


async def _require_ready(db: AsyncSession, owner: str) -> None:
    from app.services.intelligence import migration

    try:
        await migration.require_owner_ready(db, owner)
    except migration.OwnerMigrationRequired as exc:
        raise InterviewConflict(str(exc)) from exc


def _question_status(question: dict, answer: dict | None) -> str:
    explicit = question.get("status")
    if explicit in {"open", "answered", "skipped", "superseded", "withdrawn"}:
        return str(explicit)
    # Legacy rows (pre-K26) have no explicit state; derive it honestly from the
    # stored answer instead of inventing a source binding.
    if answer and answer.get("answer") and not answer.get("skipped"):
        return "answered"
    if answer and answer.get("skipped"):
        return "skipped"
    return "open"


def _question_binding(question: dict) -> dict:
    binding = question.get("binding")
    if isinstance(binding, dict) and binding:
        return dict(binding)
    if question.get("origin") == "model":
        return {"provenance": "model_derived"}
    return {"provenance": "legacy_unknown"}


def _view(row: PersonalInterview) -> InterviewRead:
    answers = row.answers or {}
    questions = []
    answered = skipped = 0
    for item in row.questions or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        answer = answers.get(item["id"]) or {}
        status = _question_status(item, answer)
        if status == "withdrawn":
            # K26: deleting a question leaves a body-free tombstone only.
            continue
        answer_text = answer.get("answer") if status == "answered" else None
        if status == "answered":
            answered += 1
        elif status == "skipped":
            skipped += 1
        questions.append(InterviewQuestionRead(
            id=item["id"],
            prompt=item.get("prompt", ""),
            answer=answer_text,
            skipped=status == "skipped",
            answered_at=(
                datetime.fromisoformat(answer["answered_at"])
                if answer.get("answered_at") else None
            ),
            status=status,
            origin=str(item.get("origin") or "user"),
            answer_revision=answer.get("revision") if answer else None,
            finding_id=answer.get("finding_id"),
            binding=_question_binding(item),
            state_history=list(item.get("state_history") or []),
        ))
    remaining = sum(
        1 for item in questions if item.status == "open"
    )
    return InterviewRead(
        id=row.id,
        topic=row.topic,
        status=row.status,
        revision=row.revision,
        questions=questions,
        answered_count=answered,
        skipped_count=skipped,
        remaining_count=remaining,
        created_at=_utc(row.created_at),
        updated_at=_utc(row.updated_at),
        question_contract=INTERVIEW_CONTRACT,
    )


async def _owned(db: AsyncSession, user_id: str, interview_id: str) -> PersonalInterview:
    row = await db.get(PersonalInterview, interview_id)
    if row is None or row.user_id != user_id or row.deleted_at is not None:
        raise LookupError("找不到该访谈")
    return row


async def _sync_questions(db: AsyncSession, owner: str, row: PersonalInterview) -> None:
    """Mark questions superseded when their bound source revision changed (K26)."""
    from app.services.intelligence import interview_policy

    await interview_policy.refresh_interview_questions(db, owner, row)


async def create_interview(
    db: AsyncSession, user_id: str, data: InterviewInput,
) -> InterviewRead:
    await check_write_scope(db, user_id)
    await _require_ready(db, user_id)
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
        prompts = [
            item.get("prompt", "") for item in existing.questions
            if item.get("origin") != "model"
        ]
        bound = [
            (item.get("binding") or {}).get("candidate_id")
            for item in existing.questions
            if item.get("origin") != "model"
        ]
        expected_bound = list(data.candidate_ids) if data.candidate_ids else [None] * len(prompts)
        if existing.topic != data.topic or prompts != data.questions or bound != expected_bound:
            raise InterviewConflict("本次创建请求已用于其他访谈")
        await _sync_questions(db, user_id, existing)
        return _view(existing)

    bindings: dict[int, dict] = {}
    if data.candidate_ids:
        if len(data.candidate_ids) != len(data.questions):
            raise InterviewConflict("候选问题与问题列表数量不一致")
        from app.services.intelligence import interview_policy

        current = await interview_policy.current_candidate_map(db, user_id)
        for index, candidate_id in enumerate(data.candidate_ids):
            candidate = current.get(str(candidate_id))
            if candidate is None:
                raise InterviewConflict("所选待核对问题已失效，请刷新后再开始访谈")
            if candidate["prompt"] != data.questions[index]:
                raise InterviewConflict("问题文本与所选证据候选不一致")
            bindings[index] = {
                "candidate_id": str(candidate_id),
                "question_version": 1,
                "pipeline": candidate.get("pipeline"),
                "topic_id": candidate.get("topic_id"),
                "topic_revision": candidate.get("binding", {}).get("topic_revision"),
                "trigger": candidate.get("trigger"),
                "relations": list(candidate.get("binding", {}).get("relations") or []),
                "finding_revisions": list(
                    candidate.get("binding", {}).get("finding_revisions") or []
                ),
                "evidence_refs": list(candidate.get("evidence_refs") or []),
                "provenance": "local_aggregation",
                "bound_at": _now().isoformat(),
            }

    moment = _now()
    questions = []
    for index, prompt in enumerate(data.questions):
        binding = bindings.get(index) or {
            "provenance": "manual_independent",
            "trigger": "manual",
            "bound_at": moment.isoformat(),
        }
        questions.append({
            "id": _question_id(key, index),
            "prompt": prompt,
            "origin": "user",
            "status": "open",
            "binding": binding,
            "state_history": [{"status": "open", "at": moment.isoformat()}],
        })
    row = PersonalInterview(
        id=str(uuid4()),
        user_id=user_id,
        request_key=key,
        topic=data.topic,
        status="active",
        questions=questions,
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
    result = []
    for row in rows:
        await _sync_questions(db, user_id, row)
        result.append(_view(row))
    return result


async def read_interview(db: AsyncSession, user_id: str, interview_id: str) -> InterviewRead:
    row = await _owned(db, user_id, interview_id)
    await _sync_questions(db, user_id, row)
    return _view(row)


def _set_question_state(
    question: dict, status: str, moment: datetime, *, reason: str | None = None,
) -> None:
    question["status"] = status
    history = list(question.get("state_history") or [])
    entry = {"status": status, "at": moment.isoformat()}
    if reason:
        entry["reason"] = reason
    history.append(entry)
    question["state_history"] = history[-20:]


async def answer_question(
    db: AsyncSession,
    user_id: str,
    interview_id: str,
    data: InterviewAnswerInput,
) -> InterviewRead:
    await check_write_scope(db, user_id)
    await _require_ready(db, user_id)
    row = await _owned(db, user_id, interview_id)
    await _sync_questions(db, user_id, row)
    answers = dict(row.answers or {})
    key = str(data.request_key)
    answer = "" if data.skipped else data.answer
    for question_id, previous in answers.items():
        if not isinstance(previous, dict) or previous.get("request_key") != key:
            continue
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
    questions = [dict(item) for item in (row.questions or []) if isinstance(item, dict)]
    question = next(
        (item for item in questions if item.get("id") == data.question_id), None
    )
    if question is None:
        raise InterviewConflict("访谈中没有这个问题")
    if question.get("status") == "withdrawn":
        raise InterviewConflict("该问题已删除")
    if question.get("status") == "superseded":
        raise InterviewConflict("该问题已因来源变化失效，请刷新后查看当前待核对问题")
    if not data.skipped and not data.answer:
        raise InterviewConflict("请填写答案，或明确选择跳过")

    previous = answers.get(data.question_id, {})
    same = (
        previous.get("answer", "") == answer
        and bool(previous.get("skipped", False)) == bool(data.skipped)
        and (previous.get("answer") or data.skipped)
    )
    if same:
        # Re-saving identical content is a true no-op: it must not bump the
        # answer version or create a duplicate derived Finding.
        return _view(row)

    moment = _now()
    old_revision = int(previous.get("revision", 0))
    new_revision = old_revision + 1
    if previous.get("answer") and not previous.get("skipped") and previous["answer"] != answer:
        from app.services.intelligence.source_changes import SourceChange, propagate

        source_id = f"{row.id}:{data.question_id}"
        change_kind = "erase" if (data.skipped or not answer) else "correct"
        await propagate(db, SourceChange(
            owner=user_id, kind="interview_answer", source_id=source_id,
            change_kind=change_kind,
            old_version=str(old_revision or 1),
            new_version=str(new_revision),
            refs=(f"interview_answer:{source_id}:{old_revision or 1}",),
            citation_ids={"interview_answer": [source_id]},
            source_prefix=f"interview:{row.id}:{data.question_id}",
            source_item=data.question_id,
            reason="访谈答案已修正" if change_kind == "correct" else "访谈答案已撤回",
        ))
        await check_write_scope(db, user_id, bump=True)

    answers[data.question_id] = {
        "answer": answer,
        "skipped": data.skipped,
        "request_key": key,
        "answered_at": moment.isoformat(),
        "revision": new_revision,
        "status": "skipped" if data.skipped else "answered",
    }
    if question.get("status") == "skipped" and not data.skipped:
        question["reopened_from"] = "skipped"
    _set_question_state(
        question, "skipped" if data.skipped else "answered", moment,
    )
    row.questions = questions
    row.answers = answers
    row.revision += 1
    row.updated_at = moment
    await db.flush()

    if not data.skipped and answer:
        # K26: the same transaction that saved the answer version also creates
        # its exact-evidence Finding candidate (one entry, one version).
        from app.services.intelligence import interview_policy

        accepted = await interview_policy.accept_answer(
            db, user_id, interview_id, data.question_id,
            expected_revision=new_revision,
        )
        if accepted is not None:
            answers[data.question_id] = {**answers[data.question_id],
                                         "finding_id": accepted["finding_id"]}
            row.answers = answers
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
    from app.services.intelligence.source_changes import SourceChange, propagate

    await check_write_scope(db, user_id)
    row = await _owned(db, user_id, interview_id)
    if row.revision != revision:
        raise InterviewConflict("访谈已更新，请重新读取后再删除")
    question_ids = list(dict.fromkeys([
        *list((row.answers or {}).keys()),
        *[item["id"] for item in row.questions if isinstance(item, dict) and item.get("id")],
    ]))
    # A1 erase：统一契约按精确题目引用清理 Claim/Finding/依赖/模型副本；
    # 题目正文随访谈删除，不再保留任何可回灌的正文副本。
    await propagate(db, SourceChange(
        owner=user_id, kind="interview_answer", source_id=interview_id,
        change_kind="erase",
        refs=tuple(f"interview_answer:{interview_id}:{qid}" for qid in question_ids),
        citation_ids={"interview_answer": [f"{interview_id}:{qid}" for qid in question_ids]},
        source_prefix=f"interview:{interview_id}",
        source_item=None,
        reason="访谈已隐私撤回",
    ))
    row.deleted_at = row.updated_at = _now()
    row.topic = ""
    row.questions = []
    row.answers = {}


async def withdraw_question(
    db: AsyncSession,
    user_id: str,
    interview_id: str,
    question_id: str,
    revision: int,
) -> InterviewRead:
    """Explicitly delete one question and erase any answer-derived copies."""
    from app.services.intelligence.source_changes import SourceChange, propagate

    await check_write_scope(db, user_id)
    row = await _owned(db, user_id, interview_id)
    if row.revision != revision:
        raise InterviewConflict("访谈已更新，请重新读取后再删除问题")
    questions = [dict(item) for item in (row.questions or []) if isinstance(item, dict)]
    question = next(
        (item for item in questions if item.get("id") == question_id), None
    )
    if question is None:
        raise InterviewConflict("访谈中没有这个问题")
    if question.get("status") == "withdrawn":
        return _view(row)
    moment = _now()
    answers = dict(row.answers or {})
    previous = answers.pop(question_id, None) or {}
    if previous.get("answer") and not previous.get("skipped"):
        source_id = f"{row.id}:{question_id}"
        await propagate(db, SourceChange(
            owner=user_id, kind="interview_answer", source_id=source_id,
            change_kind="erase",
            refs=(f"interview_answer:{source_id}:{previous.get('revision', 1)}",),
            citation_ids={"interview_answer": [source_id]},
            source_prefix=f"interview:{row.id}:{question_id}",
            source_item=question_id,
            reason="访谈问题已删除",
        ))
    question["prompt"] = ""
    question["binding"] = {}
    question["origin"] = str(question.get("origin") or "user")
    _set_question_state(question, "withdrawn", moment, reason="deleted_by_user")
    row.questions = questions
    row.answers = answers
    row.revision += 1
    row.updated_at = moment
    await db.flush()
    return _view(row)


async def append_followup(
    db: AsyncSession, user_id: str, interview_id: str, revision: int, question_id: str,
    prompt: str,
) -> InterviewRead:
    await _require_ready(db, user_id)
    row = await _owned(db, user_id, interview_id)
    await _sync_questions(db, user_id, row)
    if row.status != "active" or row.revision != revision or len(row.questions) >= 20:
        raise InterviewConflict("访谈已变化，请重新生成追问")
    if any(item.get("prompt") == prompt for item in row.questions):
        raise InterviewConflict("访谈已包含这道问题")
    moment = _now()
    row.questions = [*row.questions, {
        "id": question_id, "prompt": prompt, "origin": "model",
        "status": "open",
        "binding": {
            "provenance": "model_derived",
            "trigger": "model_followup",
            "origin_task_id": question_id,
            "bound_at": moment.isoformat(),
        },
        "state_history": [{"status": "open", "at": moment.isoformat()}],
    }]
    row.revision += 1
    row.updated_at = moment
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
