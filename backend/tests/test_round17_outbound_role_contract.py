"""Round-17 R05: evidence roles reach the wire and are bound by both digests."""

from __future__ import annotations

import json

from app.services.intelligence import outbound


def _refs() -> list[dict]:
    base = {
        "kind": "record", "source_id": "r1", "source_version": "1",
        "span_start": 0, "span_end": 4, "subject": "self",
        "category": "self_report", "modality": "assertion",
    }
    return [
        {**base, "input_id": "s1", "role": "support", "text": "支持陈述"},
        {**base, "input_id": "c1", "role": "counter", "text": "反例陈述"},
        {**base, "input_id": "x1", "role": "context", "text": "背景陈述"},
    ]


def test_shared_builder_keeps_roles_on_wire_and_in_digests():
    refs = _refs()
    preview_items = outbound.build_render_items(refs)
    preview = outbound.render("system", preview_items, schema={"type": "object"})
    payload = json.loads(preview.messages[-1]["content"])
    by_id = {item["input_id"]: item for item in payload}
    assert by_id["c1"]["role"] == "counter"
    assert by_id["x1"]["role"] == "context"
    assert all("role" in item for item in preview.items)

    # Dispatch re-renders from the same typed refs through the same builder:
    # both digests are identical, so before_dispatch cannot disagree with preview.
    dispatch = outbound.render(
        "system", outbound.build_render_items(refs), schema={"type": "object"},
    )
    assert dispatch.outbound_digest == preview.outbound_digest
    assert dispatch.evidence_digest == preview.evidence_digest

    # A role change on the wire changes the evidence view and the full contract.
    altered = [dict(item) for item in refs]
    altered[1] = {**altered[1], "role": "support"}
    flipped = outbound.render(
        "system", outbound.build_render_items(altered), schema={"type": "object"},
    )
    assert flipped.evidence_digest != preview.evidence_digest
    assert flipped.outbound_digest != preview.outbound_digest
    flipped_payload = json.loads(flipped.messages[-1]["content"])
    assert all(item["role"] != "counter" for item in flipped_payload)
