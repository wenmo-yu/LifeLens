"""Single operation definition shared by preview, authorisation and dispatch.

Preview, grant and the worker must render the *same* prompt and schema, or the
digest the user authorised would not describe what is actually sent. Every
operation therefore declares its system prompt, JSON schema and the versions
that identify that contract in one place (D1).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.services.intelligence import extraction, synthesis

EXTRACT_OPERATION = "extract"
SYNTHESIS_OPERATION = "synthesis"

EXTRACT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "candidates": {"type": "array"},
        "abstentions": {"type": "array"},
    },
}


@dataclass(frozen=True)
class OperationSpec:
    name: str
    system_prompt: str
    schema: dict
    prompt_version: str
    schema_version: str
    pipeline_version: str


def operation_for_level(level: str) -> str:
    """L3 uses the synthesis contract; L0-L2 use extraction (L0 never sends)."""
    return SYNTHESIS_OPERATION if level == "L3" else EXTRACT_OPERATION


def spec(operation: str) -> OperationSpec:
    if operation == SYNTHESIS_OPERATION:
        return OperationSpec(
            name=SYNTHESIS_OPERATION,
            system_prompt=synthesis.SYSTEM_PROMPT,
            schema=synthesis.SCHEMA,
            prompt_version=synthesis.SYNTH_PROMPT_VERSION,
            schema_version=synthesis.SYNTH_SCHEMA_VERSION,
            pipeline_version=synthesis.SYNTH_PIPELINE,
        )
    return OperationSpec(
        name=EXTRACT_OPERATION,
        system_prompt=extraction.SYSTEM_PROMPT,
        schema=EXTRACT_SCHEMA,
        prompt_version="m1-extract-prompt-2",
        schema_version="m1-extract-schema-2",
        pipeline_version="m1-extraction-2",
    )
