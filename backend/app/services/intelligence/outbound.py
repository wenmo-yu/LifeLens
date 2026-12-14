"""Single outbound renderer for user-source material (B2 / D1).

One function turns exact, authorised refs into the byte-identical view shown in
the preview and sent to the provider. Redaction is applied at render time; the
stored original and its span offsets remain authoritative, so a redacted range
can never be cited by the model. No second text store is created.

Two deliberately distinct digests are produced:

``evidence_digest``
    The user-visible evidence view: stable ``input_id``, role and the masked
    text of every selected fragment. This is what the authorisation panel shows.

``outbound_digest``
    The complete execution contract: normalised messages (system prompt + user
    content), the JSON schema, operation and policy versions, recipient
    fingerprint, redaction policy and the input/output budget upper bounds. This
    is what a technical receipt binds; it never contains a credential or a
    transport field.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from app.llm.provider import json_messages

# Shared redaction policy with the legacy chat path. Applies to URLs, e-mails
# and phone-like numbers; mapping preserves offsets for verification only.
SENSITIVE = re.compile(
    r"https?://\S+|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\d)\+?\d[\d -]{6,}\d(?!\d)"
)
REDACTION_POLICY = "alias-redact-1"
MASK = "[已遮盖]"


@dataclass(frozen=True)
class RenderedPayload:
    messages: list[dict]
    # Shown evidence view, in authorised order: {input_id, role, text}.
    items: list[dict]
    evidence_digest: str
    outbound_digest: str
    # ordered (start, end, original_length) for each redacted span, per input_id
    redaction_map: dict[str, list[dict]]

    @property
    def digest(self) -> str:
        """The authorisation digest: the complete outbound contract."""
        return self.outbound_digest


def redact(text: str) -> tuple[str, list[dict]]:
    """Return redacted text plus an offset-preserving mapping of masked spans."""
    mapping: list[dict] = []
    cursor = 0
    parts: list[str] = []
    for match in SENSITIVE.finditer(text):
        parts.append(text[cursor:match.start()])
        parts.append(MASK)
        mapping.append({
            "start": len("".join(parts)) - len(MASK),
            "source_start": match.start(),
            "source_end": match.end(),
            "original": "",  # never persist or transmit the masked original
        })
        cursor = match.end()
    parts.append(text[cursor:])
    return "".join(parts), mapping


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def payload_digest(items: list[dict]) -> str:
    """Digest of the evidence view only (stable input ids, roles, shown text)."""
    return hashlib.sha256(_canonical(items).encode("utf-8")).hexdigest()


def contract_digest(contract: dict) -> str:
    return hashlib.sha256(_canonical(contract).encode("utf-8")).hexdigest()


def render(
    system_prompt: str,
    refs: list[dict],
    *,
    schema: dict,
    redaction_policy: str = REDACTION_POLICY,
    operation: str = "",
    prompt_version: str = "",
    schema_version: str = "",
    pipeline_version: str = "",
    recipient: str | None = None,
    input_upper_bound: int | None = None,
    output_upper_bound: int | None = None,
) -> RenderedPayload:
    """Render exact source spans into one frozen outbound payload.

    ``refs`` items carry ``input_id`` and ``text`` (the exact authorised span).
    The same function is used by preview and dispatch; both digests bind the
    frozen contract and ``redaction_map`` lets a reviewer verify masking without
    revealing the original.
    """
    items: list[dict] = []
    evidence: list[dict] = []
    mapping: dict[str, list[dict]] = {}
    for ref in refs:
        identifier = str(ref.get("input_id") or ref.get("id") or "")
        text = str(ref.get("text") or "")
        if redaction_policy == REDACTION_POLICY:
            shown, spans = redact(text)
        else:
            shown, spans = text, []
        mapping[identifier] = spans
        items.append({"input_id": identifier, "id": identifier, "text": shown})
        evidence.append({
            "input_id": identifier,
            "role": str(ref.get("role") or "support"),
            "text": shown,
        })
    messages = json_messages(system_prompt, _canonical(items), schema)
    contract = {
        "operation": operation,
        "messages": messages,
        "schema": schema,
        "prompt_version": prompt_version,
        "schema_version": schema_version,
        "pipeline_version": pipeline_version,
        "redaction_policy": redaction_policy,
        "recipient": recipient,
        "input_upper_bound": input_upper_bound,
        "output_upper_bound": output_upper_bound,
    }
    return RenderedPayload(
        messages=messages,
        items=evidence,
        evidence_digest=payload_digest(evidence),
        outbound_digest=contract_digest(contract),
        redaction_map=mapping,
    )


def render_without_redaction(
    system_prompt: str, refs: list[dict], *, schema: dict,
) -> RenderedPayload:
    """Explicit no-redaction renderer for material with no sensitive pattern."""
    return render(system_prompt, refs, schema=schema, redaction_policy="none")
