"""Conservative token upper bounds for outbound budgeting (D3).

We do not claim provider-exact counts. The estimate is deliberately
conservative so the reserve is a real ceiling: a CJK character is assumed to
cost at most one token, ASCII at most half a token, plus per-message framing.
Any provider-reported overrun is recorded honestly rather than hidden.
"""

from __future__ import annotations

import json

# Per-message framing overhead used by common chat APIs (conservative).
MESSAGE_OVERHEAD = 8


def estimate_text_tokens(text: str) -> int:
    """Upper bound on tokens for ``text``.

    Counts every CJK/full-width character as one token and every two remaining
    bytes as one token, which sits above typical BPE counts for mixed Chinese.
    """
    if not text:
        return 0
    wide = sum(1 for char in text if ord(char) > 0x2E80)
    narrow = len(text) - wide
    return wide + (narrow + 1) // 2


def estimate_messages_tokens(messages: list[dict], schema: dict) -> int:
    total = 0
    for message in messages:
        role = str(message.get("role") or "")
        content = message.get("content")
        if isinstance(content, list):
            body = json.dumps(content, ensure_ascii=False)
        else:
            body = str(content or "")
        total += estimate_text_tokens(role) + estimate_text_tokens(body) + MESSAGE_OVERHEAD
    total += estimate_text_tokens(json.dumps(schema, ensure_ascii=False, sort_keys=True))
    return total


def output_upper_bound(
    *, model_max: int, budget_remaining: int, requested: int | None = None,
) -> int:
    """Maximum output tokens we may grant: never beyond model or budget."""
    # A zero/negative remaining budget is not a missing cap: it must never be
    # silently dropped and thereby inherit the model's full output ceiling.
    if model_max <= 0 or budget_remaining <= 0:
        return 0
    caps = [model_max, budget_remaining]
    if requested is not None and requested > 0:
        caps.append(requested)
    return max(0, min(caps))
