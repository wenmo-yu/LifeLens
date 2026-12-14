"""Three distinct fingerprints used by the M1 extraction kernel.

They are NOT interchangeable:

* ``coverage_key`` — the exact ordered material+model+policy that a coverage
  receipt attests to. It answers "was this material already processed?".
* ``authorization_fingerprint`` — owner + budget + purpose + recipient + level +
  versions + deletion generation + token. It answers "may we still send THIS
  material to THIS recipient for THIS budget?". Re-verified before dispatch.
* ``attempt fence`` (in worker) — pins one attempt to one lease/job revision and
  answers "may this late result still write?".

Keeping them separate prevents a coverage hit from authorising a new budget, or
a changed model/recipient from silently reusing an old authorisation.
"""

from __future__ import annotations

import hashlib
import json


def _digest(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def _field(target, name: str):
    if target is None:
        return None
    if isinstance(target, dict):
        return target.get(name)
    return getattr(target, name, None)


def model_fingerprint(target) -> str:
    """Identity of the actual outbound recipient (provider/model/endpoint/budget)."""
    return _digest({
        "provider": _field(target, "provider"),
        "model": _field(target, "model"),
        "endpoint": _field(target, "endpoint") or _field(target, "base_url"),
        "max_output_tokens": _field(target, "max_output_tokens"),
    })


def authorization_fingerprint(
    owner: str,
    *,
    target_refs: list[dict],
    purpose: str,
    budget: int,
    level: str,
    token_id: str | None,
    recipient: str,
    pipeline_version: str,
    prompt_version: str,
    schema_version: str,
    deletion_epoch: int,
    mode: str = "incremental",
    payload_digest: str | None = None,
    unit_digests: list[str] | None = None,
) -> str:
    """Bind the full send authority, including the exact outbound payload.

    ``payload_digest`` is optional only for legacy callers; every current
    preview/grant/dispatch path supplies the digest of the actual redacted
    payload so authorisation cannot diverge from what is sent.
    """
    """Bind the full authorisation scope. Any changed field invalidates dispatch."""
    return _digest({
        "owner": owner,
        "refs": [
            [
                ref.get("kind"), ref.get("source_id"), ref.get("source_version"),
                str(ref.get("identity_revision") or ""),
                ref.get("span_start"), ref.get("span_end"), ref.get("span_hash"),
                ref.get("role", "support"),
            ]
            for ref in target_refs
        ],
        "purpose": purpose,
        "budget": budget,
        "level": level,
        "token_id": token_id,
        "recipient": recipient,
        "pipeline": pipeline_version,
        "prompt": prompt_version,
        "schema": schema_version,
        "deletion_epoch": deletion_epoch,
        "mode": mode,
        "payload_digest": payload_digest,
        # Ordered per-Unit outbound digests for segmented (L1/L2) grants, so a
        # multi-unit authorisation binds the SAME byte-exact payloads as L3.
        "unit_digests": unit_digests,
    })
