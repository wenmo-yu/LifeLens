"""Durable multi-agent task trees and team mailbox (M6).

Guiding rules:

* each child task owns a separate agent session, so histories are isolated;
* the parent receives only a bounded result projection with verified citations;
* team mail is deduplicated by ``(team_id, message_key)``;
* cancelling a parent cancels the whole subtree, including queued runs;
* budget is cumulative across attempts and is never reset by a restart.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.config import MAX_AGENT_TURNS, get_settings
from app.models.evidence import Evidence
from app.models.multi import (
    TERMINAL_TASK_STATES,
    AgentTask,
    AgentTaskBudgetUse,
    AgentTeamMessage,
)
from app.models.run import TERMINAL as TERMINAL_RUN_STATES
from app.models.run import AgentRun
from app.runtime import store as runtime_store
from app.runtime.agent import continuation as run_continuation
from app.runtime.agent import store
from app.security.auth import load_run_token

MAIL_TOOLS = frozenset({"read_team_mail", "send_team_update"})
ROLE_SCOPES: dict[str, tuple[str, ...]] = {
    "researcher": ("search_evidence", "get_profile", "delegate_experts", *sorted(MAIL_TOOLS)),
    "reviewer": ("search_evidence", "get_profile", *sorted(MAIL_TOOLS)),
    "synthesizer": ("search_evidence", "get_profile", *sorted(MAIL_TOOLS)),
}
DEFAULT_ROLES = ("researcher", "reviewer", "synthesizer")
MAX_CHILDREN = 3
MAX_DELEGATION_DEPTH = 2
MAX_PROJECTION_CHARS = 2000
DEFAULT_TEAM_OUTPUT_TOKENS = 18_000


class MultiAgentConflict(ValueError):
    """The requested task tree contradicts durable state."""


class ExpertCapacity(store.AgentQueueFull):
    def __init__(self, available: int):
        super().__init__("Reduce the number of experts or continue without delegation")
        self.available = available


def _digest(value: Any) -> str:
    body = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


async def _budget_use(session: AsyncSession, task_id: str) -> AgentTaskBudgetUse:
    record = await session.get(AgentTaskBudgetUse, task_id)
    if record is None:
        record = AgentTaskBudgetUse(task_id=task_id)
        session.add(record)
        await session.flush()
    return record


async def create_team(
    session: AsyncSession,
    *,
    user_id: str,
    workspace_id: str,
    title: str,
    inputs: list[dict[str, Any]],
    token_id: str | None,
    budget: dict[str, Any] | None = None,
    parent_tools: set[str] | None = None,
    child_specs: dict[str, dict] | None = None,
    owner_task_id: str | None = None,
    depth: int = 1,
    model_policy: dict | None = None,
) -> tuple[AgentTask, list[AgentTask]]:
    """Create one parent and up to three role-scoped child runs.

    Each child gets its own session and run. The parent task is a coordinator
    row only; it never executes a model turn itself.
    """

    if not title.strip() or len(title) > 200:
        raise MultiAgentConflict("title must contain 1-200 characters")
    if not 1 <= len(inputs) <= MAX_CHILDREN:
        raise MultiAgentConflict(f"a team needs 1-{MAX_CHILDREN} child inputs")
    if not all(isinstance(item, dict) for item in inputs):
        raise MultiAgentConflict("Every expert input must be an object")
    limits = budget or {}
    turn_limit = limits.get("max_turns", 6)
    output_limit = limits.get("max_output_tokens", DEFAULT_TEAM_OUTPUT_TOKENS)
    input_limit = limits.get("max_input_bytes", get_settings().agent_run_input_bytes)
    if type(turn_limit) is not int or not 1 <= turn_limit <= MAX_AGENT_TURNS:
        raise MultiAgentConflict(f"max_turns must be an integer from 1 to {MAX_AGENT_TURNS}")
    if type(output_limit) is not int or not 1024 <= output_limit <= 100_000:
        raise MultiAgentConflict("max_output_tokens must be an integer from 1024 to 100000")
    if type(input_limit) is not int or not 6000 <= input_limit <= 3_000_000:
        raise MultiAgentConflict("Invalid shared prompt budget")
    roles = [str(item.get("role", "")).strip() for item in inputs]
    if len(set(roles)) != len(roles) or any(role not in ROLE_SCOPES for role in roles):
        raise MultiAgentConflict("child roles must be unique and registered")
    await runtime_store.scope(session, user_id)
    await runtime_store.require_run_actor(session, user_id, token_id)
    available = await store.available_agent_slots(session, user_id)
    if len(inputs) > available:
        raise ExpertCapacity(min(MAX_CHILDREN, available))
    token = await load_run_token(session, token_id, user_id) if token_id else None
    caller_scopes = set(token.scopes) if token else {"read", "write", "manage"}
    team_id = str(uuid.uuid4())
    parent = AgentTask(
        owner_task_id=owner_task_id,
        user_id=user_id,
        workspace_id=workspace_id,
        team_id=team_id,
        role="coordinator",
        title=title[:200],
        input=title[:200],
        status="waiting",
        budget={"max_children": MAX_CHILDREN, **(budget or {})},
    )
    session.add(parent)
    await session.flush()

    children: list[AgentTask] = []
    for item in inputs:
        role = str(item["role"])
        snapshot = (child_specs or {}).get(role)
        child_policy = dict(model_policy or {})
        allowed = set(ROLE_SCOPES[role])
        if "manage" not in caller_scopes:
            if "read" not in caller_scopes:
                allowed.intersection_update({"send_team_update", "delegate_experts"})
            if "write" not in caller_scopes:
                allowed.difference_update({"send_team_update", "delegate_experts"})
        if depth >= MAX_DELEGATION_DEPTH:
            allowed.discard("delegate_experts")
        if parent_tools is not None:
            allowed.intersection_update(parent_tools)
        limits = {
            "max_turns": turn_limit,
            "max_output_tokens": output_limit // len(inputs),
            "max_input_bytes": input_limit // len(inputs),
        }
        if snapshot is not None:
            allowed.intersection_update(snapshot.get("tool_scopes", []))
            child_policy = dict(snapshot.get("model_policy", child_policy))
            current = get_settings()
            ceilings = {
                "max_turns": current.agent_max_turns,
                "max_output_tokens": current.agent_model_max_tokens * current.agent_max_turns,
                "max_input_bytes": current.agent_run_input_bytes,
            }
            # Unknown legacy limits fail closed. A retry may use the original
            # allocation up to today's service limit and never refills its team.
            for key in limits:
                value = snapshot.get(key)
                if type(value) is not int or value < 1:
                    raise MultiAgentConflict(f"Original expert has no valid {key} budget")
                limits[key] = min(value, ceilings[key])
        text = str(item.get("input", "")).strip()
        if not text or len(text) > 20_000:
            raise MultiAgentConflict(f"{role} input must contain 1-20000 characters")
        child_session = await store.create_session(
            session, user_id=user_id, title=f"{title[:80]} / {role}", workspace_id=workspace_id
        )
        request_key = f"team:{team_id}:{role}"
        run, _created = await store.submit_turn(
            session,
            user_id=user_id,
            session_id=child_session.id,
            text=f"[{role}] {text}",
            token_id=token_id,
            request_key=request_key,
        )
        run.payload = {
            **(run.payload or {}),
            "role": {
                "tool_allowlist": sorted(allowed), "expert": role,
                "model_policy": child_policy,
            },
            "delegation_depth": depth,
            "agent_limits": limits,
        }
        child = AgentTask(
            user_id=user_id,
            workspace_id=workspace_id,
            team_id=team_id,
            parent_id=parent.id,
            role=role,
            title=f"{title[:100]} / {role}",
            input=text,
            status="queued",
            budget={
                "tool_scopes": sorted(allowed), "delegation_depth": depth,
                "model_policy": child_policy, **limits,
            },
            session_id=child_session.id,
            run_id=run.id,
        )
        session.add(child)
        await session.flush()  # materialise the UUID before keying the budget row
        await _budget_use(session, child.id)
        children.append(child)
    await session.flush()
    return parent, children


async def linked_teams(session: AsyncSession, run_id: str) -> list[AgentTask]:
    return list(await session.scalars(select(AgentTask).where(
        AgentTask.run_id == run_id, AgentTask.parent_id.is_(None),
    ).order_by(AgentTask.created_at.desc(), AgentTask.id)))


async def member_for_run(
    session: AsyncSession, run_id: str, session_id: str, user_id: str,
) -> AgentTask | None:
    return await session.scalar(select(AgentTask).where(
        AgentTask.user_id == user_id, AgentTask.run_id == run_id,
        AgentTask.session_id == session_id,
    ).order_by(AgentTask.parent_id.is_(None), AgentTask.created_at.desc(), AgentTask.id).limit(1))


async def _tree_root(session: AsyncSession, run: AgentRun) -> AgentTask | AgentRun | None:
    root = await member_for_run(session, run.id, run.session_id, run.user_id)
    if root is None:
        return run
    visited = set()
    while root is not None and (parent_id := root.parent_id or root.owner_task_id):
        if parent_id in visited:
            return None
        visited.add(parent_id)
        root = await get_task(session, user_id=run.user_id, task_id=parent_id)
    if root is None or root.run_id is None:
        return root
    if root.run_id == run.id:
        return run
    return await session.scalar(select(AgentRun).where(
        AgentRun.id == root.run_id, AgentRun.user_id == run.user_id,
    ).options(undefer(AgentRun.payload)).with_for_update())


async def reserve_tool_call(session: AsyncSession, run: AgentRun, limit: int) -> bool:
    """Debit a Run and its tree under the caller's user-scope lock."""
    state = dict(run.payload or {})
    used = int(state.get("tool_calls_used", 0))
    if used >= limit:
        return False
    root = await _tree_root(session, run)
    if root is None or (isinstance(root, AgentRun) and root.status in TERMINAL_RUN_STATES):
        return False
    shared = root.budget if isinstance(root, AgentTask) else root.payload or {}
    count = int(shared.get("tree_tool_calls_used", shared.get("tool_calls_used", 0)))
    if count >= limit:
        return False
    shared = {**shared, "tree_tool_calls_used": count + 1}
    if isinstance(root, AgentTask):
        root.budget = shared
    else:
        root.payload = shared
    run.payload = {**(shared if root is run else state), "tool_calls_used": used + 1}
    return True


async def record_execution_time(
    session: AsyncSession, *, claim: store.AgentClaim, elapsed_ms: int,
) -> None:
    await runtime_store.scope(session, claim.user_id)
    run = await session.get(
        AgentRun, claim.run_id, options=(undefer(AgentRun.payload),), with_for_update=True,
    )
    if run is None or run.input_epoch != await runtime_store.read_scope(
        session, claim.user_id, runtime_store.DELETION,
    ):
        return
    root = await _tree_root(session, run)
    if isinstance(root, AgentTask):
        budget = root.budget
        spent = int(budget.get("tree_execution_ms", 0))
        root.budget = {**budget, "tree_execution_ms": spent + elapsed_ms}
    elif isinstance(root, AgentRun):
        payload = root.payload or {}
        spent = int(payload.get("tree_execution_ms", 0))
        root.payload = {**payload, "tree_execution_ms": spent + elapsed_ms}


async def delegate(
    session: AsyncSession, *, run: AgentRun, args: dict, invocation_id: str,
    args_digest: str, continuation: dict | None,
) -> dict:
    prior = await linked_teams(session, run.id)
    parent = next((team for team in prior if team.budget.get("invocation") == invocation_id), None)
    if parent is not None:
        if parent.budget.get("args_digest") != args_digest:
            raise MultiAgentConflict("Delegation ID already used for different inputs")
        if parent.status == "waiting":
            return {"team_id": parent.team_id, "waiting": True}
        mail = await read_mail(
            session, user_id=run.user_id, team_id=parent.team_id, recipient_task_id=parent.id,
            limit=8,
        )
        return {
            **(parent.result or {}), "team_id": parent.team_id, "status": parent.status,
            "mail": [item.payload for item in mail],
        }
    if len(prior) >= 3 or any(team.status == "waiting" for team in prior):
        raise MultiAgentConflict("The run's delegation limit was reached")
    if not continuation or not isinstance(args.get("experts"), list):
        raise MultiAgentConflict("Delegation requires a tool continuation and expert inputs")
    owner = await store.get_session(session, run.user_id, run.session_id)
    if owner is None:
        raise MultiAgentConflict("The parent session is unavailable")
    payload = dict(run.payload or {})
    role = payload.get("role") or {}
    depth = int(payload.get("delegation_depth", 1 if role.get("expert") else 0))
    if depth >= MAX_DELEGATION_DEPTH:
        raise MultiAgentConflict("The expert delegation depth limit was reached")
    owner_task = await member_for_run(session, run.id, run.session_id, run.user_id)
    owner_task_id = owner_task.id if owner_task and owner_task.parent_id else None
    settings = get_settings()
    reserved_input = int(payload.get("reserved_input_bytes", 0))
    reserved_output = int(payload.get("reserved_output_tokens", 0))
    # Allocate at most half the remaining shared budget so the parent can
    # consume the results and write a conclusion after the team settles.
    limits = payload.get("agent_limits") or {}
    input_ceiling = min(settings.agent_run_input_bytes, limits.get("max_input_bytes", 3_000_000))
    output_ceiling = settings.agent_model_max_tokens * settings.agent_max_turns
    output_ceiling = min(output_ceiling, limits.get("max_output_tokens", output_ceiling))
    input_budget = (input_ceiling - reserved_input) // 2
    remaining_output = output_ceiling - reserved_output
    output_budget = min(100_000, remaining_output // 2)
    if input_budget < 6000 or output_budget < 1024:
        raise MultiAgentConflict("The parent run has insufficient budget for experts")
    parent_tools = set(role.get("tool_allowlist", [])) if role else None
    parent, _ = await create_team(
        session, user_id=run.user_id, workspace_id=owner.workspace_id,
        title=str(args.get("title") or ""), inputs=args["experts"], token_id=run.actor_token_id,
        budget={
            "invocation": invocation_id, "args_digest": args_digest,
            "max_input_bytes": input_budget, "max_output_tokens": output_budget,
        },
        parent_tools=parent_tools,
        owner_task_id=owner_task_id,
        depth=depth + 1,
        model_policy=role.get("model_policy"),
    )
    parent.run_id, parent.session_id = run.id, run.session_id
    payload["reserved_input_bytes"] = reserved_input + input_budget
    payload["reserved_output_tokens"] = reserved_output + output_budget
    run.payload = run_continuation.replace(payload, {
        "kind": "waiting_experts",
        "invocation_id": invocation_id, "args_digest": args_digest, "turn": continuation,
    })
    run.status, run.error_code = "interrupted", "awaiting_experts"
    run.lease_owner = run.lease_until = None
    await store._append(session, run, None, "team.waiting", {
        "team_id": parent.team_id, "depth": depth + 1, "owner_task_id": owner_task_id,
    })
    return {"team_id": parent.team_id, "waiting": True}


async def get_task(
    session: AsyncSession, *, user_id: str, task_id: str
) -> AgentTask | None:
    return await session.scalar(
        select(AgentTask).where(AgentTask.id == task_id, AgentTask.user_id == user_id)
    )


async def retry_task(
    session: AsyncSession,
    *,
    user_id: str,
    task_id: str,
    token_id: str | None,
) -> tuple[AgentTask, list[AgentTask]]:
    """Re-run a failed team as a *new* team; history is never rewritten.

    A leaf task is retried with its own role and input. A coordinator is retried
    with its children's roles and inputs, because the coordinator holds no prompt
    of its own. Terminal state of the old team is left untouched, so "retry" is
    always an additive fact.
    """

    task = await session.get(AgentTask, task_id)
    if task is None or task.user_id != user_id:
        raise MultiAgentConflict("task not found")

    if task.parent_id is None:
        children = list(
            await session.scalars(
                select(AgentTask)
                .where(AgentTask.user_id == user_id, AgentTask.parent_id == task.id)
                .order_by(AgentTask.created_at, AgentTask.id)
            )
        )
        inputs = [
            {"role": child.role, "input": child.input}
            for child in children
            if child.role in ROLE_SCOPES and child.input.strip()
        ]
    else:
        children = [task]
        inputs = [{"role": task.role, "input": task.input}]

    inputs = [item for item in inputs if item["role"] in ROLE_SCOPES]
    if not inputs:
        raise MultiAgentConflict("nothing to retry")

    # create_team requires unique roles; a coordinator with duplicate roles can
    # only happen after a schema change, so trim instead of failing outright.
    seen: set[str] = set()
    unique = []
    for item in inputs:
        if item["role"] in seen:
            continue
        seen.add(item["role"])
        unique.append(item)

    return await create_team(
        session,
        user_id=user_id,
        workspace_id=task.workspace_id,
        title=f"重跑：{task.title or task.id[:8]}"[:200],
        inputs=unique,
        token_id=token_id,
        child_specs={child.role: child.budget for child in children},
        depth=max((child.budget.get("delegation_depth", 1) for child in children), default=1),
    )


async def list_team_tasks(
    session: AsyncSession, *, user_id: str, team_id: str
) -> list[AgentTask]:
    result = []
    teams = {team_id}
    for _ in range(MAX_DELEGATION_DEPTH):
        rows = list(await session.scalars(
            select(AgentTask)
            .where(AgentTask.user_id == user_id, AgentTask.team_id.in_(teams))
            .order_by(AgentTask.created_at, AgentTask.id)
        ))
        result.extend(rows)
        leaves = [row.id for row in rows if row.parent_id is not None]
        if not leaves:
            break
        teams = set(await session.scalars(select(AgentTask.team_id).where(
            AgentTask.user_id == user_id, AgentTask.owner_task_id.in_(leaves),
        )))
        if not teams:
            break
    return result


async def append_mail(
    session: AsyncSession,
    *,
    user_id: str,
    team_id: str,
    message_key: str,
    payload: dict,
    citations: list[str] | None = None,
    sender_task_id: str | None = None,
    recipient_task_id: str | None = None,
) -> AgentTeamMessage:
    """Append a mailbox message once; duplicate keys return the stored row."""

    if not message_key or len(message_key) > 128:
        raise MultiAgentConflict("message_key must contain 1-128 characters")
    if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > 16_000:
        raise MultiAgentConflict("Mailbox payload exceeds the size limit")
    await runtime_store.scope(session, user_id)
    members = {task.id for task in await list_team_tasks(session, user_id=user_id, team_id=team_id)}
    if not members:
        raise MultiAgentConflict("Team not found")
    if any(member not in members for member in (sender_task_id, recipient_task_id) if member):
        raise MultiAgentConflict("Mailbox sender and recipient must belong to this team")
    existing = await session.scalar(
        select(AgentTeamMessage).where(
            AgentTeamMessage.team_id == team_id, AgentTeamMessage.message_key == message_key
        )
    )
    if existing is not None:
        if (
            _digest(existing.payload) != _digest(payload)
            or existing.sender_task_id != sender_task_id
            or existing.recipient_task_id != recipient_task_id
            or existing.citations != list(citations or [])
        ):
            raise MultiAgentConflict("message_key was reused with a different payload")
        return existing
    message = AgentTeamMessage(
        team_id=team_id,
        task_id=sender_task_id,
        sender_task_id=sender_task_id,
        recipient_task_id=recipient_task_id,
        message_key=message_key,
        payload=payload,
        citations=list(citations or []),
    )
    session.add(message)
    await session.flush()
    return message


async def read_mail(
    session: AsyncSession, *, user_id: str, team_id: str, recipient_task_id: str | None = None,
    limit: int = 100,
) -> list[AgentTeamMessage]:
    membership = select(AgentTask.team_id).where(
        AgentTask.user_id == user_id, AgentTask.team_id == team_id,
    )
    query = select(AgentTeamMessage).where(
        AgentTeamMessage.team_id == team_id, AgentTeamMessage.team_id.in_(membership),
    )
    if recipient_task_id:
        query = query.where(
            (AgentTeamMessage.recipient_task_id == recipient_task_id)
            | (AgentTeamMessage.recipient_task_id.is_(None))
        )
    rows = await session.scalars(
        query.order_by(AgentTeamMessage.created_at.desc(), AgentTeamMessage.id.desc()).limit(limit)
    )
    return list(reversed(rows.all()))


async def _verified_citations(
    session: AsyncSession, *, user_id: str, citations: list[str]
) -> tuple[list[str], list[str]]:
    if not citations:
        return [], []
    found = set(
        await session.scalars(
            select(Evidence.id).where(Evidence.user_id == user_id, Evidence.id.in_(citations))
        )
    )
    return sorted(found), sorted(set(citations) - found)


async def project_result(
    session: AsyncSession, *, user_id: str, task: AgentTask
) -> dict:
    """Bound a child result and drop citations that no longer exist."""

    result = task.result or {}
    text = str(result.get("text", ""))[:MAX_PROJECTION_CHARS]
    raw_citations = [str(value) for value in result.get("citations", []) or []]
    verified, unverified = await _verified_citations(
        session, user_id=user_id, citations=raw_citations
    )
    return {
        "task_id": task.id,
        "role": task.role,
        "status": task.status,
        "text": text,
        "citations": verified,
        "unverified_citations": unverified,
        "truncated": len(str(result.get("text", ""))) > MAX_PROJECTION_CHARS,
    }


async def record_budget(
    session: AsyncSession,
    *,
    task_id: str,
    run_id: str | None = None,
    attempt: int = 0,
    usage: dict[str, int] | None = None,
    estimated_cost_usd: float = 0.0,
) -> AgentTaskBudgetUse:
    """Cumulative budget accounting, idempotent for one run/attempt sync."""

    record = await _budget_use(session, task_id)
    if run_id and record.last_run_id == run_id and record.last_attempt == attempt:
        return record
    record.attempts = max(record.attempts, max(0, attempt))
    record.input_tokens += max(0, int((usage or {}).get("input_tokens", 0)))
    record.output_tokens += max(0, int((usage or {}).get("output_tokens", 0)))
    record.estimated_cost_usd = round(record.estimated_cost_usd + max(0.0, estimated_cost_usd), 8)
    if run_id:
        record.last_run_id = run_id
        record.last_attempt = attempt
    await session.flush()
    return record


async def _cancel_run(
    session: AsyncSession, task: AgentTask, *, reason: str,
) -> bool:
    run_id = task.run_id
    if not run_id:
        return True
    run = await runtime_store.get_run(session, task.user_id, run_id, lock=True)
    if run is None:
        return True
    if run.status in TERMINAL_RUN_STATES:
        if task.parent_id is not None:
            record_run_result(task, run)
        return run.status == "cancelled"
    run.fencing_token += 1
    await runtime_store.close_running_steps(session, run, "cancelled")
    await runtime_store.end(session, run, "cancelled", reason=reason)
    return True


async def cancel_task_tree(
    session: AsyncSession, *, user_id: str, task_id: str, reason: str = "cancelled_by_user"
) -> AgentTask | None:
    await runtime_store.scope(session, user_id)
    root = await session.get(AgentTask, task_id, populate_existing=True, with_for_update=True)
    if root is None or root.user_id != user_id:
        return None
    if root.status in TERMINAL_TASK_STATES:
        return root
    children = list(
        await session.scalars(
            select(AgentTask).where(
                or_(AgentTask.parent_id == task_id, AgentTask.owner_task_id == task_id),
                AgentTask.user_id == user_id,
            ).order_by(AgentTask.id)
        )
    )
    cancelled_children = 0
    for child in children:
        if child.status not in TERMINAL_TASK_STATES:
            cancelled = await cancel_task_tree(
                session, user_id=user_id, task_id=child.id, reason="parent_cancelled",
            )
            cancelled_children += int(cancelled is not None and cancelled.status == "cancelled")
    if await _cancel_run(session, root, reason=reason):
        root.status = "cancelled"
        root.error = reason
        root.result = {"reason": reason, "cancelled_children": cancelled_children}
    await session.flush()
    if root.parent_id:
        await refresh_parent(session, user_id=user_id, parent_id=root.parent_id)
    await session.refresh(root)
    return root


async def refresh_parent(
    session: AsyncSession, *, user_id: str, parent_id: str
) -> AgentTask | None:
    """Project finished children onto a waiting parent; no deadlock waiting."""

    parent = await get_task(session, user_id=user_id, task_id=parent_id)
    if parent is None or parent.status != "waiting":
        return parent
    children = list(
        await session.scalars(
            select(AgentTask).where(
                AgentTask.parent_id == parent_id, AgentTask.user_id == user_id
            )
        )
    )
    if not children or any(child.status not in TERMINAL_TASK_STATES for child in children):
        return parent
    projections = [await project_result(session, user_id=user_id, task=child) for child in children]
    statuses = {child.status for child in children}
    parent.status = (
        "succeeded" if statuses == {"succeeded"} else
        "cancelled" if "cancelled" in statuses else "failed"
    )
    parent.result = {
        "children": projections,
        "projection_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
    }
    if parent.status != "succeeded":
        parent.error = "child_task_failed"
    await session.flush()
    return parent


async def reconcile_finished_children(session: AsyncSession) -> None:
    """Repair task projections when a scheduler exits after committing a Run."""
    orphaned = (await session.execute(
        select(AgentTask.user_id, AgentTask.id)
        .join(AgentRun, AgentTask.run_id == AgentRun.id)
        .where(
            AgentTask.parent_id.is_(None), AgentTask.status == "waiting",
            AgentRun.status.in_(("failed", "cancelled")),
        ).order_by(AgentTask.user_id, AgentTask.id).limit(30)
    )).all()
    for user_id, task_id in orphaned:
        await cancel_task_tree(session, user_id=user_id, task_id=task_id)
        await refresh_parent(session, user_id=user_id, parent_id=task_id)

    rows = (await session.execute(
        select(AgentTask, AgentRun).join(AgentRun, AgentTask.run_id == AgentRun.id).where(
            AgentTask.parent_id.is_not(None),
            AgentTask.status.not_in(TERMINAL_TASK_STATES),
            AgentRun.status.in_(TERMINAL_RUN_STATES),
        ).order_by(AgentTask.user_id, AgentTask.id).limit(30)
    )).all()
    parents: set[tuple[str, str]] = set()
    for task, run in rows:
        await runtime_store.scope(session, task.user_id)
        await session.refresh(task)
        if task.status in TERMINAL_TASK_STATES:
            continue
        await session.refresh(run, ["status", "result", "error_code"])
        record_run_result(task, run)
        result = run.result or {}
        await record_budget(
            session, task_id=task.id, run_id=run.id, attempt=run.attempts,
            usage=result.get("usage") or {},
        )
        parents.add((task.user_id, task.parent_id))
    child = AgentTask.__table__.alias("unfinished_child")
    parents.update((await session.execute(
        select(AgentTask.user_id, AgentTask.id).where(
            AgentTask.status == "waiting", AgentTask.parent_id.is_(None),
            ~select(child.c.id).where(
                child.c.parent_id == AgentTask.id, child.c.status.not_in(TERMINAL_TASK_STATES),
            ).exists(),
        ).order_by(AgentTask.updated_at).limit(30)
    )).all())
    for user_id, parent_id in sorted(parents):
        await runtime_store.scope(session, user_id)
        await refresh_parent(session, user_id=user_id, parent_id=parent_id)


def record_run_result(task: AgentTask, run: AgentRun) -> None:
    task.status = {
        "succeeded": "succeeded", "failed": "failed", "cancelled": "cancelled",
        "waiting_confirmation": "waiting", "interrupted": "queued",
    }.get(run.status, "running")
    task.error = run.error_code
    if run.result:
        task.result = {
            **(task.result or {}),
            "text": str(run.result.get("message", "")),
            "citations": [
                str(item["evidence_id"]) for item in run.result.get("citations") or []
                if isinstance(item, dict) and item.get("evidence_id")
            ],
            "usage": run.result.get("usage") or {},
        }
