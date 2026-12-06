"""Career tools exposed to the agent loop.

Every tool is registered with a JSON schema, a side-effect class and the scope
it needs. Identity always comes from the capability, never from model-supplied
arguments. Read tools keep their original behaviour; write tools require a
matching, approved ledger entry and are deduplicated by invocation id.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.provider import LLMProvider
from app.models.agent import AgentApproval, AgentArtifact, AgentToolLedger
from app.models.audit import AuditEvent
from app.models.evidence import Evidence
from app.models.run import AgentRun
from app.retrieval.service import search_evidence
from app.runtime.agent import career_tools, file_broker, multi, personal_tools
from app.runtime.agent.store import AgentQueueFull
from app.services.profile import read_profile
from app.services.profile_state import read_build_status

MAX_NOTE_TITLE = 200
MAX_NOTE_CONTENT = 20_000
MAX_EVIDENCE_IDS = 50


@dataclass(frozen=True)
class ToolContext:
    """Trusted execution context; the model never controls these fields."""

    run_id: str
    session_id: str = ""
    invocation_id: str | None = None
    approval_id: str | None = None
    approved: bool = False
    args_digest: str = ""
    actor_token_id: str | None = None
    fencing_token: int | None = None
    reauthorize: Callable[[], Awaitable[None]] | None = None
    continuation: dict | None = None
    result_allowed: Callable[[str], Awaitable[bool]] | None = None
    provider: LLMProvider | None = None
    personal_selection: dict | None = None


ToolHandler = Callable[[AsyncSession, str, dict, ToolContext], Awaitable[dict]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: dict
    side_effect: str
    scope: str
    handler: ToolHandler


class ToolRejected(Exception):
    def __init__(
        self, code: str, message: str, *, persist: bool = False, details: dict | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        # True when a durable failure record was written and must survive the
        # gateway's error path (which otherwise rolls the transaction back).
        self.persist = persist
        self.details = details or {}


def digest_args(args: dict) -> str:
    """Canonical digest shared by the CLI and the gateway."""

    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


async def _search_evidence(
    session: AsyncSession, user_id: str, args: dict[str, Any], _context: ToolContext
) -> dict:
    query = str(args.get("query", "")).strip()
    if not query or len(query) > 2000:
        raise ToolRejected("invalid_args", "query must contain 1-2000 characters")
    limit = int(args.get("limit", 5))
    if not 1 <= limit <= 20:
        raise ToolRejected("invalid_args", "limit must be between 1 and 20")
    items, diagnostics = await search_evidence(
        user_id=user_id, query=query, session=session, limit=limit
    )
    return {
        "items": [
            {
                "evidence_id": item.get("evidence_id"),
                "source_name": item.get("source_name"),
                "source_type": item.get("source_type"),
                "content": item.get("content"),
            }
            for item in items
        ],
        "retrieval": diagnostics,
    }


async def _get_profile(
    session: AsyncSession, user_id: str, args: dict[str, Any], _context: ToolContext
) -> dict:
    items = await read_profile(session, user_id)
    return {
        "freshness": await read_build_status(session, user_id),
        "items": [
            {
                "category": item.category,
                "name": item.name,
                "level": item.level,
                "confidence": item.confidence,
                "evidence_ids": item.evidence_ids,
            }
            for item in items
        ]
    }


async def _save_career_note(
    session: AsyncSession, user_id: str, args: dict[str, Any], context: ToolContext
) -> dict:
    """Write one note and its ledger entry in a single transaction.

    The ledger is the idempotency authority: the same invocation with the same
    digest returns the stored result without creating a second artifact.
    """

    title = str(args.get("title", "")).strip()
    content = str(args.get("content", ""))
    raw_evidence = args.get("evidence_ids", []) or []
    if not title or len(title) > MAX_NOTE_TITLE:
        raise ToolRejected("invalid_args", f"title must contain 1-{MAX_NOTE_TITLE} characters")
    if not content or len(content) > MAX_NOTE_CONTENT:
        raise ToolRejected(
            "invalid_args", f"content must contain 1-{MAX_NOTE_CONTENT} characters"
        )
    if not isinstance(raw_evidence, list) or len(raw_evidence) > MAX_EVIDENCE_IDS:
        raise ToolRejected(
            "invalid_args", f"evidence_ids must be a list of at most {MAX_EVIDENCE_IDS} ids"
        )
    if any(not isinstance(item, str) or not item for item in raw_evidence):
        raise ToolRejected("invalid_args", "evidence_ids must contain non-empty strings")
    evidence_ids = list(dict.fromkeys(raw_evidence))
    if evidence_ids:
        visible = set(
            await session.scalars(
                select(Evidence.id).where(
                    Evidence.user_id == user_id, Evidence.id.in_(evidence_ids)
                )
            )
        )
        missing = [item for item in evidence_ids if item not in visible]
        if missing:
            raise ToolRejected(
                "invalid_args", "evidence_ids must reference the current user's evidence"
            )

    existing = await session.scalar(
        select(AgentToolLedger).where(
            AgentToolLedger.run_id == context.run_id,
            AgentToolLedger.invocation_id == context.invocation_id,
        )
    )
    if existing is not None:
        if existing.args_digest != context.args_digest:
            raise ToolRejected(
                "tool_ledger_conflict", "invocation was already recorded with a different digest"
            )
        if existing.status != "succeeded":
            raise ToolRejected(
                "tool_ledger_incomplete",
                f"invocation is already {existing.status}; refusing to report a result",
            )
        return dict(existing.result or {})

    ledger = AgentToolLedger(
        user_id=user_id,
        session_id=context.session_id or None,
        run_id=context.run_id,
        invocation_id=context.invocation_id or "",
        tool="save_career_note",
        args_digest=context.args_digest,
        approval_id=context.approval_id,
        status="pending",
    )
    session.add(ledger)
    await session.flush()
    try:
        artifact = AgentArtifact(
            user_id=user_id,
            session_id=context.session_id or None,
            run_id=context.run_id,
            kind="career_note",
            title=title,
            content=content,
            citations=[{"evidence_id": item} for item in evidence_ids],
        )
        session.add(artifact)
        await session.flush()
        result = {
            "artifact_id": artifact.id,
            "title": title,
            "evidence_count": len(evidence_ids),
        }
        ledger.status = "succeeded"
        ledger.result = result
        ledger.error = None
        await session.flush()
        return result
    except Exception as exc:  # a failed write is never reported as a success
        ledger.status = "failed"
        ledger.error = f"{type(exc).__name__}: {exc}"[:500]
        await session.flush()
        raise ToolRejected("tool_write_failed", "artifact write failed", persist=True) from exc


async def _delegate_experts(
    session: AsyncSession, user_id: str, args: dict[str, Any], context: ToolContext,
) -> dict:
    run = await session.get(AgentRun, context.run_id)
    if (
        run is None or run.user_id != user_id or run.session_id != context.session_id
        or run.status != "running" or not context.invocation_id
    ):
        raise ToolRejected("delegation_unavailable", "Delegation requires an active run")
    try:
        return await multi.delegate(
            session, run=run, args=args, invocation_id=context.invocation_id,
            args_digest=context.args_digest, continuation=context.continuation,
        )
    except multi.MultiAgentConflict as exc:
        raise ToolRejected("delegation_unavailable", str(exc)) from exc
    except multi.ExpertCapacity as exc:
        raise ToolRejected(
            "queue_full", str(exc), details={"available_children": exc.available},
        ) from exc
    except AgentQueueFull as exc:
        raise ToolRejected("queue_full", str(exc)) from exc


async def _read_team_mail(
    session: AsyncSession, user_id: str, args: dict, context: ToolContext,
) -> dict:
    member = await multi.member_for_run(session, context.run_id, context.session_id, user_id)
    if member is None:
        raise ToolRejected("team_required", "Mailbox is available to active team members")
    rows = await multi.read_mail(
        session, user_id=user_id, team_id=member.team_id, recipient_task_id=member.id, limit=8,
    )
    return {"messages": [row.payload for row in rows]}


async def _send_team_update(
    session: AsyncSession, user_id: str, args: dict, context: ToolContext,
) -> dict:
    member = await multi.member_for_run(session, context.run_id, context.session_id, user_id)
    if member is None or not context.invocation_id:
        raise ToolRejected("team_required", "Mailbox is available to active team members")
    message = args.get("message")
    if not isinstance(message, str) or not message.strip() or len(message) > 2000:
        raise ToolRejected("invalid_args", "Team updates must contain 1-2000 characters")
    try:
        row = await multi.append_mail(
            session, user_id=user_id, team_id=member.team_id,
            message_key=f"{context.run_id}:{context.invocation_id}",
            payload={"role": member.role, "message": message.strip()},
            sender_task_id=member.id, recipient_task_id=member.parent_id,
        )
    except multi.MultiAgentConflict as exc:
        raise ToolRejected("mail_conflict", str(exc)) from exc
    return {"message_id": row.id}


TOOLS: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (
        ToolSpec(
            name="search_evidence",
            description="Search the user's career evidence for a claim or requirement.",
            schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 2000},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            side_effect="read",
            scope="read",
            handler=_search_evidence,
        ),
        ToolSpec(
            name="get_profile",
            description="Read structured profile items with their supporting evidence ids.",
            schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            side_effect="read",
            scope="read",
            handler=_get_profile,
        ),
        ToolSpec(
            name="save_career_note",
            description="Save a career note with optional references to the user's evidence.",
            schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "minLength": 1, "maxLength": MAX_NOTE_TITLE},
                    "content": {"type": "string", "minLength": 1, "maxLength": MAX_NOTE_CONTENT},
                    "evidence_ids": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "maxItems": MAX_EVIDENCE_IDS,
                    },
                },
                "required": ["title", "content"],
                "additionalProperties": False,
            },
            side_effect="write",
            scope="agent.artifact.write",
            handler=_save_career_note,
        ),
        ToolSpec(
            name="read_workspace_file",
            description="Read a small granted UTF-8 file and its version for a later write.",
            schema={
                "type": "object",
                "properties": {"path": {"type": "string", "minLength": 1, "maxLength": 500}},
                "required": ["path"],
                "additionalProperties": False,
            },
            side_effect="read",
            scope="workspace.read",
            handler=file_broker.read_file,
        ),
        ToolSpec(
            name="delegate_experts",
            description="Ask 1–3 career experts for evidence review or synthesis.",
            schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "maxLength": 200},
                    "experts": {
                        "type": "array", "minItems": 1, "maxItems": 3,
                        "items": {
                            "type": "object",
                            "properties": {
                                "role": {"enum": list(multi.ROLE_SCOPES)},
                                "input": {"type": "string", "maxLength": 20000},
                            },
                            "required": ["role", "input"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["title", "experts"],
                "additionalProperties": False,
            },
            side_effect="delegate",
            scope="agent.delegate",
            handler=_delegate_experts,
        ),
        ToolSpec(
            name="read_team_mail",
            description="Read the latest messages addressed to this team member.",
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            side_effect="read",
            scope="agent.team",
            handler=_read_team_mail,
        ),
        ToolSpec(
            name="send_team_update",
            description="Send a progress update to the coordinator, or broadcast as coordinator.",
            schema={
                "type": "object",
                "properties": {"message": {"type": "string", "minLength": 1, "maxLength": 2000}},
                "required": ["message"],
                "additionalProperties": False,
            },
            side_effect="coordination",
            scope="agent.team",
            handler=_send_team_update,
        ),
        ToolSpec(
            name="write_workspace_file",
            description=(
                "Write a granted UTF-8 file. Use the read version, or null for a new file."
            ),
            schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "minLength": 1, "maxLength": 500},
                    "content": {"type": "string", "minLength": 1, "maxLength": 1_048_576},
                    "expected_version": {"type": ["string", "null"]},
                },
                "required": ["path", "content", "expected_version"],
                "additionalProperties": False,
            },
            side_effect="write",
            scope="workspace.write",
            handler=file_broker.write_file,
        ),
    )
}


TOOLS.update({
    handler.__name__: ToolSpec(
        name=handler.__name__, description=description,
        schema={
            "type": "object", "properties": properties,
            "required": required, "additionalProperties": False,
        },
        side_effect="read", scope="read", handler=handler,
    )
    for handler, description, properties, required in career_tools.SPECS
})
TOOLS["save_career_report"] = ToolSpec(
    name="save_career_report",
    description="Save a generated career report draft after the user reviews and approves it.",
    schema={
        "type": "object", "required": ["result_id"], "additionalProperties": False,
        "properties": {"result_id": {"type": "string", "minLength": 1, "maxLength": 36}},
    },
    side_effect="write", scope="agent.report.write", handler=career_tools.save_report_draft,
)
TOOLS.update({
    handler.__name__: ToolSpec(
        name=handler.__name__, description=description,
        schema={"type": "object", "properties": properties, "required": required,
                "additionalProperties": False},
        side_effect="write", scope="agent.career.write", handler=handler,
    )
    for handler, description, properties, required in career_tools.WRITE_SPECS
})


PERSONAL_READ_SCOPE = "personal.selected.read"
_IDS = {"type": "array", "items": {"type": "string"}}
_PERSONAL_TOOL_SCHEMAS = {
    "get_personal_context": {
        "type": "object",
        "properties": {
            "purpose": {"type": "string", "enum": ["self", "planning", "export"]},
            "record_ids": {**_IDS, "maxItems": 5},
            "claim_ids": {**_IDS, "maxItems": 10},
            "goal_ids": {**_IDS, "maxItems": 6},
            "decision_ids": {**_IDS, "maxItems": 10},
            "career_entry_ids": {**_IDS, "maxItems": 10},
        },
        "additionalProperties": False,
    },
    "search_personal_sources": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "maxLength": 200},
            "purpose": {"type": "string", "enum": ["self", "planning", "export"]},
            "source_types": {"type": "array", "items": {
                "type": "string",
                "enum": ["record", "claim", "goal", "decision", "career"],
            }},
            "offset": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50},
        },
        "additionalProperties": False,
    },
    "list_personal_claims": {
        "type": "object",
        "properties": {
            "purpose": {"type": "string", "enum": ["self", "planning", "export"]},
            "claim_ids": {**_IDS, "minItems": 1, "maxItems": 10},
        },
        "required": ["claim_ids"], "additionalProperties": False,
    },
    "list_personal_goals": {
        "type": "object",
        "properties": {"goal_ids": {**_IDS, "minItems": 1, "maxItems": 6}},
        "required": ["goal_ids"], "additionalProperties": False,
    },
    "read_personal_decisions": {
        "type": "object",
        "properties": {"decision_ids": {**_IDS, "minItems": 1, "maxItems": 10}},
        "required": ["decision_ids"], "additionalProperties": False,
    },
    "read_career_entries": {
        "type": "object",
        "properties": {"career_entry_ids": {**_IDS, "minItems": 1, "maxItems": 10}},
        "required": ["career_entry_ids"], "additionalProperties": False,
    },
    "get_resource_ledger": {
        "type": "object",
        "properties": {"week": {"type": "string", "format": "date"}},
        "required": ["week"], "additionalProperties": False,
    },
}
_PERSONAL_DESCRIPTIONS = {
    "get_personal_context": "Read explicitly selected personal sources",
    "search_personal_sources": "Search local personal sources with pagination",
    "list_personal_claims": "Read explicitly selected confirmed personal claims",
    "list_personal_goals": "Read explicitly selected personal goals",
    "read_personal_decisions": "Read explicitly selected personal decisions",
    "read_career_entries": "Read explicitly selected career dossier entries",
    "get_resource_ledger": "Read the selected week's resource ledger",
}
for name, schema in _PERSONAL_TOOL_SCHEMAS.items():
    TOOLS[name] = ToolSpec(
        name=name, description=_PERSONAL_DESCRIPTIONS[name],
        handler=getattr(personal_tools, name), side_effect="read",
        scope=PERSONAL_READ_SCOPE, schema=schema,
    )


def personal_selection_allowed(
    name: str, args: dict, selection: dict | None,
) -> bool:
    """Server-side check that a personal read stays inside the run selection."""
    spec = TOOLS.get(name)
    if spec is None or spec.scope != PERSONAL_READ_SCOPE:
        return True
    if not isinstance(selection, dict) or not selection:
        return False
    purpose = args.get("purpose", selection.get("purpose", "self"))
    if purpose != selection.get("purpose", "self"):
        return False
    if name == "get_resource_ledger":
        return bool(selection.get("ledger_week")) and args.get("week") == selection["ledger_week"]
    fields = {
        "record_ids": "record_ids",
        "claim_ids": "claim_ids",
        "goal_ids": "goal_ids",
        "decision_ids": "decision_ids",
        "career_entry_ids": "career_entry_ids",
    }
    for field, selection_field in fields.items():
        values = [str(value) for value in args.get(field, [])]
        if values and not set(values) <= set(selection.get(selection_field, [])):
            return False
    if name == "search_personal_sources":
        requested = args.get("source_types") or selection.get("source_types") or []
        allowed = set(selection.get("source_types") or requested)
        if not set(requested) <= allowed:
            return False
        return any(selection.get(field) for field in fields)
    if not any(args.get(field) for field in fields) and name not in {
        "search_personal_sources", "get_resource_ledger",
    }:
        return False
    return True


def _visible_spec(spec: ToolSpec, personal_read_enabled: bool) -> bool:
    if spec.scope == PERSONAL_READ_SCOPE:
        return personal_read_enabled
    return True


def definitions(personal_read_enabled: bool = False) -> list[dict]:
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.schema,
            "side_effect": spec.side_effect,
        }
        for spec in TOOLS.values() if _visible_spec(spec, personal_read_enabled)
    ]


def read_tools(personal_read_enabled: bool = False) -> list[str]:
    return sorted(
        name for name, spec in TOOLS.items()
        if spec.side_effect == "read" and _visible_spec(spec, personal_read_enabled)
    )


def write_tools() -> list[str]:
    return sorted(name for name, spec in TOOLS.items() if spec.side_effect == "write")


async def invoke(
    session: AsyncSession,
    *,
    user_id: str,
    name: str,
    args: dict[str, Any],
    run_id: str,
    session_id: str = "",
    invocation_id: str | None = None,
    approval_id: str | None = None,
    approved: bool = False,
    args_digest: str | None = None,
    actor_token_id: str | None = None,
    fencing_token: int | None = None,
    reauthorize: Callable[[], Awaitable[None]] | None = None,
    continuation: dict | None = None,
    result_allowed: Callable[[str], Awaitable[bool]] | None = None,
    provider: LLMProvider | None = None,
    selected_personal_read: bool = False,
    personal_selection: dict | None = None,
) -> dict:
    spec = TOOLS.get(name)
    if spec is None:
        raise ToolRejected("unknown_tool", f"Tool is not registered: {name}")
    if spec.scope == PERSONAL_READ_SCOPE and not selected_personal_read:
        raise ToolRejected("personal_selection_required", "Personal sources require task consent")
    # Model-supplied identity is never authoritative; reject it loudly so the
    # failure is visible in tests instead of silently ignored.
    for forbidden in ("user_id", "workspace_id", "session_id"):
        if forbidden in args:
            raise ToolRejected("identity_in_args", f"{forbidden} must not be supplied by the model")

    digest = digest_args(args)
    if args_digest is not None and args_digest != digest:
        raise ToolRejected("invalid_digest", "Tool arguments do not match the supplied digest")
    context = ToolContext(
        run_id=run_id,
        session_id=session_id,
        invocation_id=invocation_id,
        approval_id=approval_id,
        approved=approved,
        args_digest=digest,
        actor_token_id=actor_token_id,
        fencing_token=fencing_token,
        reauthorize=reauthorize,
        continuation=continuation,
        result_allowed=result_allowed,
        provider=provider,
        personal_selection=personal_selection,
    )
    if spec.side_effect == "write":
        prior = await session.scalar(
            select(AgentToolLedger).where(
                AgentToolLedger.run_id == run_id,
                AgentToolLedger.invocation_id == (invocation_id or ""),
            )
        )
        if prior is not None and (
            prior.args_digest != digest
            or prior.tool != name
            or prior.user_id != user_id
            or (prior.session_id or "") != session_id
        ):
            raise ToolRejected(
                "tool_ledger_conflict", "invocation was already recorded by another tool or digest"
            )
        if not invocation_id or not approval_id or not approved:
            raise ToolRejected("approval_required", "Write tools require an approved invocation")
        approval = await session.scalar(
            select(AgentApproval).where(
                AgentApproval.id == approval_id,
                AgentApproval.run_id == run_id,
                AgentApproval.user_id == user_id,
                AgentApproval.session_id == session_id,
                AgentApproval.invocation_id == invocation_id,
                AgentApproval.tool == name,
                AgentApproval.args_digest == digest,
                AgentApproval.status == "approved",
            )
        )
        if approval is None:
            raise ToolRejected(
                "approval_mismatch", "Approval does not match this write invocation"
            )
        if name in career_tools.WRITES and prior is not None:
            if prior.status != "succeeded":
                raise ToolRejected("tool_ledger_incomplete", "This approved save is incomplete")
            return dict(prior.result or {})
    elif spec.side_effect not in {"read", "delegate", "coordination"}:
        raise ToolRejected("approval_required", f"Unsupported side effect: {spec.side_effect}")

    try:
        effective_args = args
        if personal_selection is not None and spec.scope == PERSONAL_READ_SCOPE:
            effective_args = {**args, "purpose": personal_selection.get("purpose", "self")}
            if name == "search_personal_sources" and not args.get("source_types"):
                effective_args["source_types"] = personal_selection.get("source_types") or [
                    kind for kind, field in personal_tools.SELECTION_FIELDS.items()
                    if personal_selection.get(field)
                ]
        result = await spec.handler(session, user_id, effective_args, context)
    except ToolRejected:
        raise
    except file_broker.BrokerRejected as exc:
        raise ToolRejected(exc.code, exc.message, persist=exc.persist) from exc
    except (TypeError, ValueError) as exc:
        raise ToolRejected("invalid_args", str(exc)) from exc
    if name in career_tools.WRITES:
        session.add(AgentToolLedger(
            user_id=user_id, session_id=session_id, run_id=run_id,
            invocation_id=invocation_id, tool=name, args_digest=digest,
            approval_id=approval_id, status="succeeded", result=result,
        ))
    session.add(
        AuditEvent(
            user_id=user_id,
            action=f"agent.tool.{name}",
            resource_type="agent_run",
            resource_id=run_id,
            details={"side_effect": spec.side_effect},
        )
    )
    await session.flush()
    return result
