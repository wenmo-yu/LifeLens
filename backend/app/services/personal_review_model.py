"""Time-limited scheduled analysis of aggregate review data."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from pydantic import ValidationError
from sqlalchemy import case, select, update

from app.core.config import get_settings
from app.llm.provider import ModelUnavailable, json_messages
from app.models.access_token import AccessToken
from app.models.personal_planning import PersonalDecisionModelTask as Task
from app.models.personal_reflection import PersonalReview, PersonalReviewSchedule
from app.runtime.store import StaleInput, check_write_scope, scope
from app.schemas.personal_model import ReviewOutput
from app.schemas.personal_planning import DecisionModelConsent
from app.security.auth import Principal
from app.services import personal_decision_model as consent
from app.services import personal_model as bound

OPERATION = "scheduled_review_analysis"
RUN_SECONDS = 180
PERIOD_DRAFT = "按周期计划自动生成的汇总，待用户确认"
FIELDS = (
    "insufficient_data", "plan_count", "action_count", "completed_action_count",
    "known_actual_minutes", "unknown_actual_entries", "week_capacity_minutes",
)


def _target():
    return consent.model_target("personal-scheduled-1")


def authorized_until(schedule: PersonalReviewSchedule) -> datetime | None:
    if not schedule.model_grant:
        return None
    return datetime.fromisoformat(schedule.model_grant["expires_at"])


async def _owned(db, user_id: str, schedule_id: str) -> PersonalReviewSchedule:
    row = await db.get(PersonalReviewSchedule, schedule_id, populate_existing=True)
    if row is None or row.user_id != user_id:
        raise LookupError("找不到该排程")
    return row


def _preview(row: PersonalReviewSchedule, days: int) -> dict:
    target = _target()
    if row.status != "active" or target is None:
        raise bound.Conflict("请先启用排程并配置可授权的模型")
    data = {
        "target": target.model_dump(), "days": days, "fields": list(FIELDS),
        "period_type": row.period_type, "next_period": row.period_start.isoformat(),
    }
    return {"fingerprint": bound._digest([row.id, row.updated_at.isoformat(), data]), **data}


async def preview(db, owner: str, schedule_id: str, days: int):
    return _preview(await _owned(db, owner, schedule_id), days)


async def change_grant(
    db, actor: Principal, schedule_id: str, days: int, data: DecisionModelConsent | None,
):
    token_id = await consent._lock_actor(db, actor)
    schedule = await _owned(db, actor.user_id, schedule_id)
    if data is None:
        await clear_grant(db, schedule)
    else:
        checked = _preview(schedule, days)
        if checked["fingerprint"] != data.fingerprint:
            raise bound.Conflict("排程或服务已更新，请重新预览")
        if not schedule.model_grant or schedule.model_grant["id"] != str(data.request_key):
            await clear_grant(db, schedule)
            schedule.model_grant = {
                "id": str(data.request_key), "actor": token_id, "target": checked["target"],
                "expires_at": (datetime.now(UTC) + timedelta(days=days)).isoformat(),
            }
    await db.commit()
    return {"authorized_until": authorized_until(schedule)}


async def clear_grant(db, schedule: PersonalReviewSchedule) -> None:
    grant = schedule.model_grant
    if not grant:
        return
    tasks = await db.scalars(select(Task).where(
        Task.user_id == schedule.user_id, Task.operation == OPERATION,
    ))
    for task in tasks:
        if not task.selection or task.selection.get("schedule_id") != schedule.id:
            continue
        if task.status == "completed":
            row = await db.get(PersonalReview, task.decision_id)
            if row is not None and row.status == "draft" and "model_advice" in row.input_snapshot:
                row.input_snapshot = {
                    key: value for key, value in row.input_snapshot.items() if key != "model_advice"
                }
        task.status = "revoked"
    schedule.model_grant = None
    from app.runtime.epochs import bump_epoch

    await bump_epoch(db)


async def queue(db, schedule: PersonalReviewSchedule, review_id: str) -> None:
    grant = schedule.model_grant
    until = authorized_until(schedule)
    target = _target()
    if not grant or not until or target is None:
        return
    now = datetime.now(UTC)
    if until <= now or target.model_dump() != grant["target"]:
        return
    identifier = str(uuid5(NAMESPACE_URL, f"lifelens:scheduled-model:{review_id}"))
    if await db.get(Task, (schedule.user_id, identifier)) is not None:
        return
    db.add(Task(
        user_id=schedule.user_id, id=identifier, actor_token_id=grant["actor"],
        decision_id=review_id, decision_revision=1, operation=OPERATION,
        selection={"schedule_id": schedule.id, "grant_id": grant["id"]},
        authorization={
            **grant["target"], "receipt_contract": bound.RECEIPT_CONTRACT,
        },
        fingerprint=bound._digest([review_id, grant["id"]]),
        status="ready", expires_at=min(until, now + timedelta(hours=24)), created_at=now,
    ))


async def _check(db, owner: str, identifier: str, expected: str):
    try:
        await check_write_scope(db, owner)
    except StaleInput as exc:
        raise bound.Conflict("账户已注销") from exc
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner)
    except migration_service.OwnerMigrationRequired as exc:
        raise bound.Conflict(str(exc)) from exc
    task = await db.get(Task, (owner, identifier), populate_existing=True, with_for_update=True)
    if (
        task is None or task.operation != OPERATION or task.status != expected
        or consent._expires_at(task) <= datetime.now(UTC)
    ):
        raise bound.Conflict("排程任务已撤回或过期")
    row = await _owned(db, owner, task.selection["schedule_id"])
    grant = row.model_grant
    # A recurring grant has its own expiry. Its issuing credential remains
    # accountable for revocation and key rotation after the browser session ends.
    token = await db.get(AccessToken, task.actor_token_id, populate_existing=True)
    still_authorized = (
        token is not None and token.user_id == owner and token.active and token.audience == "api"
        and token.key_version == get_settings().auth_token_key_version and "manage" in token.scopes
    )
    now = datetime.now(UTC)
    target = _target()
    stored_target = {
        key: value for key, value in (task.authorization or {}).items()
        if key != "receipt_contract"
    }
    if (
        not grant or row.status != "active" or grant["id"] != task.selection["grant_id"]
        or grant["actor"] != task.actor_token_id or authorized_until(row) <= now
        or not still_authorized
        or target is None or target.model_dump() != stored_target
    ):
        raise bound.Conflict("排程授权已撤回、过期或模型已变更")
    review = await db.get(PersonalReview, task.decision_id, populate_existing=True)
    if (
        review is None or review.user_id != owner or review.deleted_at is not None
        or review.status != "draft" or review.revision != task.decision_revision
        or review.findings != PERIOD_DRAFT
    ):
        raise bound.Conflict("汇总草稿已变化")
    return task, review, target


async def process_one(factory) -> bool:
    async with factory() as db:
        now = datetime.now(UTC)
        # Terminalize abandoned admissions without another paid dispatch. Guard the update
        # so a worker that already committed a result cannot be overwritten by this sweep.
        expired = await db.execute(update(Task).where(
            Task.operation == OPERATION, Task.expires_at <= now,
            Task.status.in_(("ready", "running", "admitted")),
        ).values(status=case(
            (Task.status == "admitted", "unknown"),
            (Task.status == "running", "failed"),
            else_="expired",
        )))
        if expired.rowcount:
            await db.commit()
        else:
            await db.rollback()
        if _target() is None:
            return False
        candidate = (await db.execute(select(Task.user_id, Task.id).where(
            Task.operation == OPERATION, Task.status == "ready", Task.expires_at > now,
        ).order_by(Task.created_at, Task.id).limit(1))).first()
        if candidate is None:
            return False
        owner, identifier = candidate
        claimed = False
        try:
            task, review, target = await _check(db, owner, identifier, "ready")
            payload = {
                "period_start": review.period_start.isoformat(),
                "period_end": review.period_end.isoformat(),
                "summary": {key: review.summary.get(key) for key in FIELDS},
            }
            messages = json_messages(
                "根据周期计数给出简短的观察和建议。保留未知量，不推断未提供的经历或趋势。",
                bound._json(payload), ReviewOutput.model_json_schema(),
            )
            if len(bound._json(messages).encode()) > target.max_input_bytes:
                raise bound.Conflict("排程输入超出授权额度")
            task.status = "running"
            task.expires_at = min(consent._expires_at(task), now + timedelta(seconds=RUN_SECONDS))
            await db.commit()
            claimed = True

            async def admit():
                outbound, _, _ = await _check(db, owner, identifier, "running")
                outbound.status = "admitted"
                await db.commit()

            async with asyncio.timeout(RUN_SECONDS):
                value, usage = await consent._provider(target).generate_json_with_usage(
                    messages=messages, operation=OPERATION,
                    max_output_tokens=target.max_output_tokens, before_dispatch=admit,
                    max_response_bytes=consent.MAX_RESPONSE_BYTES,
                )
            output = ReviewOutput.model_validate(value).model_dump()
            if usage.get("output_tokens", 0) > target.max_output_tokens:
                raise bound.Conflict("模型返回超出额度")
            task, review, _ = await _check(db, owner, identifier, "admitted")
            review.input_snapshot = {
                **review.input_snapshot,
                "model_advice": {
                    **output, "provider": target.provider, "model": target.model,
                    "schedule_id": task.selection["schedule_id"],
                },
            }
            task.status, task.usage = "completed", usage
            await db.commit()
        except (
            bound.Conflict, LookupError, ModelUnavailable, TimeoutError, ValidationError,
        ) as exc:
            await db.rollback()
            await scope(db, owner)
            task = await db.get(
                Task, (owner, identifier), populate_existing=True, with_for_update=True,
            )
            active = {"running", "admitted"} if claimed else {"ready"}
            if task is not None and task.status in active:
                uncertain = task.status == "admitted" and (
                    isinstance(exc, (ModelUnavailable, TimeoutError))
                    or consent._expires_at(task) <= datetime.now(UTC)
                )
                task.status = "unknown" if uncertain else "failed"
                await db.commit()
    return True
