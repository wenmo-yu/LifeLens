"""Controlled MCP tool execution (M8 + M9).

Two gates, in order:

1. **Admission** (`mcp_connectors`): the connector must be enabled, the tool must
   be on its allowlist, the caller scope must be sufficient and the reviewed
   config digest must match.
2. **Execution boundary** (`sandbox`): the server process starts inside the
   AppContainer with no capabilities, receives no host secrets, and is killed
   after the call. There is no unsandboxed path.

A connector without a launch spec is admitted but still returns
``execution_unavailable`` — that is the original fail-closed behaviour and stays
the default for records created before launch specs existed.
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.agent import AgentSession
from app.models.mcp_connector import AgentMcpConnector
from app.runtime import sandbox
from app.runtime.agent import mcp_client
from app.runtime.agent import mcp_connectors as admission

MODEL_TOOL_PREFIX = "mcp_"
MAX_MODEL_TOOLS = 20


@dataclass(frozen=True)
class McpDecision:
    handled: bool
    ok: bool
    code: str
    message: str
    result: dict | None = None


@dataclass(frozen=True)
class McpModelTool:
    name: str
    qualified_name: str
    config_digest: str

    def definition(self) -> dict:
        return {
            "name": self.name,
            "description": (
                f"Call the reviewed read-only MCP tool {self.qualified_name}. "
                "Pass this tool's arguments as a JSON object."
            ),
            "parameters": {"type": "object", "additionalProperties": True},
        }


async def model_tools(
    session: AsyncSession, *, user_id: str, session_id: str, caller_scopes: tuple[str, ...],
) -> list[McpModelTool]:
    """Offer only explicitly enabled, reviewed read-only tools to ordinary sessions."""

    if not sandbox.supported() or not {"read", "manage"}.intersection(caller_scopes):
        return []
    records = await session.scalars(
        select(AgentMcpConnector)
        .where(
            AgentMcpConnector.user_id == user_id,
            AgentMcpConnector.workspace_id == select(AgentSession.workspace_id).where(
                AgentSession.id == session_id, AgentSession.user_id == user_id,
                AgentSession.status == "active",
            ).scalar_subquery(),
            AgentMcpConnector.state == "enabled",
            AgentMcpConnector.revoked.is_(False),
            AgentMcpConnector.required_scope == "read",
        )
        .order_by(AgentMcpConnector.namespace)
    )
    offered: list[McpModelTool] = []
    for record in records:
        if not record.launch_command:
            continue
        for tool in sorted(record.allowed_tools):
            qualified = f"{record.namespace}.{tool}"
            # OpenAI-compatible tool names cannot contain the MCP namespace dot.
            # Binding the alias to the reviewed digest also invalidates stale calls.
            suffix = hashlib.sha256(f"{qualified}:{record.config_digest}".encode()).hexdigest()
            name = f"{MODEL_TOOL_PREFIX}{record.namespace[:20]}_{tool[:16]}_{suffix[:20]}"
            offered.append(McpModelTool(name, qualified, record.config_digest))
            if len(offered) == MAX_MODEL_TOOLS:
                return offered
    return offered


def is_mcp_tool(name: str) -> bool:
    """A namespaced tool name looks like '<namespace>.<tool>'."""

    return isinstance(name, str) and "." in name and admission.NAMESPACE_RE.match(
        name.split(".", 1)[0]
    ) is not None


def _tool_name(qualified_name: str) -> str:
    return qualified_name.split(".", 1)[1]


async def _call(
    *, command: list[str], cwd: str | None, tool: str, arguments: dict, timeout: float
) -> dict:
    """Start the server in the sandbox, call one tool, always tear it down."""

    process = None
    try:
        async with asyncio.timeout(timeout):
            process = await sandbox.popen(
                list(command),
                cwd=Path(cwd) if cwd else Path.cwd(),
                env={"PYTHONUNBUFFERED": "1"},
            )
            client = mcp_client.StdioMcpClient(process.stdout, process.stdin)
            await client.initialize(min(timeout, 15.0))
            return await client.call_tool(tool, arguments, timeout)
    except TimeoutError as exc:
        raise mcp_client.McpTimeout(f"tool exceeded {timeout}s") from exc
    finally:
        if process is not None:
            try:
                process.terminate()
                await asyncio.wait_for(process.wait(), timeout=10)
            except (TimeoutError, OSError):
                pass
            finally:
                process.close()


async def execute(
    session: AsyncSession,
    *,
    user_id: str,
    qualified_name: str,
    workspace_id: str = "default",
    arguments: dict | None = None,
    config_digest_supplied: str | None = None,
    # Caller scopes come from the trusted invocation context, never the model.
    caller_scopes: tuple[str, ...] | set[str] = ("read",),
) -> McpDecision:
    namespace = qualified_name.split(".", 1)[0]
    record = await session.scalar(
        select(AgentMcpConnector).where(
            AgentMcpConnector.user_id == user_id,
            AgentMcpConnector.workspace_id == workspace_id,
            AgentMcpConnector.namespace == namespace,
        ).execution_options(populate_existing=True)
    )
    if record is None:
        return McpDecision(True, False, "connector_not_found", "No such connector")
    allowed, reason = admission.admit(
        record,
        qualified_name=qualified_name,
        caller_scopes=caller_scopes,
        config_digest_supplied=config_digest_supplied,
    )
    if not allowed:
        return McpDecision(True, False, reason, "MCP tool was not admitted")

    tool = _tool_name(qualified_name)
    if tool not in (record.allowed_tools or []):
        return McpDecision(True, False, "tool_not_allowed", "Tool is not on the allowlist")
    if not record.launch_command:
        # Admitted but not executable: no reviewed launch spec was recorded.
        return McpDecision(
            True,
            False,
            "execution_unavailable",
            "Connector has no launch command; register one to enable execution",
        )
    if not sandbox.supported():
        return McpDecision(
            True,
            False,
            "sandbox_unavailable",
            "MCP execution requires the AppContainer sandbox (Windows only)",
        )

    settings = get_settings()
    timeout = float(getattr(settings, "agent_mcp_timeout_seconds", 30.0))
    try:
        result = await _call(
            command=list(record.launch_command),
            cwd=record.launch_cwd,
            tool=tool,
            arguments=arguments or {},
            timeout=timeout,
        )
    except sandbox.SandboxUnavailable as exc:
        return McpDecision(True, False, "sandbox_unavailable", str(exc)[:200])
    except mcp_client.McpTimeout:
        return McpDecision(True, False, "tool_timeout", f"tool exceeded {timeout}s")
    except mcp_client.McpProtocolError as exc:
        return McpDecision(True, False, "tool_protocol_error", f"{exc.code}: {exc.message}"[:200])
    except OSError as exc:
        return McpDecision(True, False, "tool_failed", type(exc).__name__)

    if result.get("is_error"):
        return McpDecision(True, False, "tool_error", "Tool reported an error", result)
    return McpDecision(True, True, "ok", "", result)
