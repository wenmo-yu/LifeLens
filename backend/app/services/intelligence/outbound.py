"""Single outbound renderer for user-source material (B2).

One function turns exact, authorised refs into the byte-identical view shown in
the preview and sent to the provider. Redaction is applied at render time; the
stored original and its span offsets remain authoritative, so a redacted range
can never be cited by the model. No second text store is created.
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
    digest: str
    # ordered (start, end, original_length) for each redacted span, per input_id
    redaction_map: dict[str, list[dict]]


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


def payload_digest(items: list[dict]) -> str:
    return hashlib.sha256(
        json.dumps(items, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def render(
    system_prompt: str,
    refs: list[dict],
    *,
    schema: dict,
    redaction_policy: str = REDACTION_POLICY,
) -> RenderedPayload:
    """Render exact source spans into one frozen outbound payload.

    ``refs`` items carry ``input_id`` and ``text`` (the exact authorised span).
    The same function is used by preview and dispatch; ``digest`` binds the
    frozen payload and ``redaction_map`` lets a reviewer verify masking without
    revealing the original.
    """
    items: list[dict] = []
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
    return RenderedPayload(
        messages=json_messages(system_prompt, json.dumps(items, ensure_ascii=False), schema),
        digest=payload_digest(items),
        redaction_map=mapping,
    )


def render_without_redaction(
    system_prompt: str, refs: list[dict], *, schema: dict,
) -> RenderedPayload:
    """Explicit no-redaction renderer for material with no sensitive pattern."""
    return render(system_prompt, refs, schema=schema, redaction_policy="none")
