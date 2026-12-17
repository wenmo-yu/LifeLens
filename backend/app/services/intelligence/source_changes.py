"""Unified source-change contract (A1/A2/A4).

Every material change to an owned source flows through one typed event. This
module is a *coordinator*: it stores no text and creates no parallel source
repository. It dispatches, inside the caller's existing business transaction,
to the authoritative services that own claims, findings, dependencies and
generation fences.

The contract distinguishes five change kinds because they have different
life-cycle consequences:

* ``append``      - new information; prior versions stay valid history.
* ``correct``     - an old statement was corrected; current derivatives become
                    needs-revalidation (never silently rewritten).
* ``reclassify``  - subject/permission changed; both authority and use are re-checked.
* ``unlink``      - a source association was removed (e.g. one import batch);
                    derivatives stay until the last effective edge is gone.
* ``erase``       - privacy withdrawal; derived bodies and copies are purged.

Callers must pass the precise scope (source refs, versions) so invalidation is
exact and never leaks to a re-confirmed newer version.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

ChangeKind = Literal["append", "correct", "reclassify", "unlink", "erase"]


@dataclass(frozen=True)
class SourceChange:
    """One source mutation, expressed against the owning entity's version."""

    owner: str
    kind: str
    source_id: str
    change_kind: ChangeKind
    old_version: str | None = None
    new_version: str | None = None
    identity_revision: int | None = None
    # Precise refs affected, e.g. ["record:<id>:1"]. Empty means the whole entity.
    refs: tuple[str, ...] = field(default_factory=tuple)
    reason: str = ""
    # Claim source_refs use a domain-specific prefix (e.g. interview: rather
    # than interview_answer:); set explicitly when it differs from kind.
    source_prefix: str | None = None
    # Sub-item within the source (e.g. one interview question) for narrow
    # ModelTask receipt invalidation; None means the whole source.
    source_item: str | None = None
    # Exact citation source_ids to invalidate, keyed by ``kind``. Some source
    # ids themselves contain ":" (e.g. interview_id:question_id), so this is
    # explicit rather than parsed from canonical refs.
    citation_ids: dict[str, list[str]] | None = None


def _source_prefix(change: SourceChange) -> str:
    """Canonical source string used by claim/version source_refs."""
    return change.source_prefix or f"{change.kind}:{change.source_id}"


def _group_refs(
    refs: tuple[str, ...], fallback_kind: str, fallback_id: str,
) -> dict[str, list[str]]:
    """Group canonical ``kind:id[:version]`` refs by kind into source ids."""
    grouped: dict[str, list[str]] = {}
    for raw in refs:
        parts = str(raw).split(":")
        if len(parts) >= 2 and parts[0] and parts[1]:
            grouped.setdefault(parts[0], []).append(parts[1])
    if not grouped:
        grouped[fallback_kind] = [fallback_id]
    return grouped


async def _invalidate_grouped(db, owner, grouped: dict[str, list[str]], reason: str) -> int:
    from app.services.intelligence import findings as finding_service

    total = 0
    for kind, ids in grouped.items():
        total += await finding_service.invalidate_sources(db, owner, kind, sorted(set(ids)), reason)
    return total


async def propagate(db: AsyncSession, change: SourceChange) -> dict:
    """Apply one source change across all authorities, in the caller's txn.

    Returns a body-free summary for receipts/logging. Exact text is never copied
    here; each authority re-resolves the current source under its own gate.
    """
    from app.services import personal_dependency as dependency
    from app.services import personal_profile as profile
    from app.services.intelligence import findings as finding_service

    summary: dict = {"kind": change.kind, "change_kind": change.change_kind}
    prefix = _source_prefix(change)

    if change.change_kind == "append":
        # New information never invalidates prior legal derivatives.
        summary["claims_flagged"] = 0
        summary["findings_invalidated"] = 0
        return summary

    # Any non-append change rewrites or erases current authority; never let a
    # backup restore silently rewind it to the pre-change state (F8).
    from app.runtime.epochs import bump_epoch

    await bump_epoch(db)

    if change.change_kind in ("correct", "reclassify"):
        summary["claims_flagged"] = await profile.flag_source_claims(db, change.owner, prefix)
        targets = None
        if change.citation_ids:
            targets = {
                kind: [(sid, change.old_version) for sid in ids]
                for kind, ids in change.citation_ids.items()
            }
        summary["findings_invalidated"] = await finding_service.mark_sources_stale(
            db, change.owner, change.kind, list(change.refs) or [change.source_id],
            reason=change.reason or "来源已修正", targets=targets,
        )
        # Legacy ModelTask receipts: mark their applied targets stale, never
        # delete. This is the same authority adapted to the unified contract.
        from app.services import personal_model as model

        summary["model_ops_staled"] = await model.mark_source_stale_for_change(
            db, change.owner, change.kind, change.source_id, source_item=change.source_item
        )
        # Exact-version propagation: only the affected source node, never every
        # version of the entity. K08: versions are opaque strings (may be a hash
        # or a compound id), so we invalidate any real non-empty version by exact
        # match - not just decimal ones. A non-matching string simply affects 0
        # rows, never over-invalidating another version.
        for ref in change.refs:
            version = ref.rsplit(":", 1)[-1] if ":" in ref else ""
            if version:
                await dependency.invalidate_edge(
                    db, change.owner, change.kind, change.source_id, version,
                    reason=change.reason or "来源已修正", propagate=True,
                )
        return summary

    grouped = change.citation_ids or _group_refs(change.refs, change.kind, change.source_id)

    if change.change_kind == "unlink":
        # Only the specific association is withdrawn; derivatives survive while
        # other effective edges still resolve. Findings compute remaining exact
        # support themselves; no version is silently revived.
        summary["findings_invalidated"] = await _invalidate_grouped(
            db, change.owner, grouped, change.reason or "来源关联已移除"
        )
        return summary

    # erase: privacy withdrawal - strongest, purges bodies and copies.
    from app.services import personal_model as model
    from app.services import personal_reflection as reflection
    from app.services.intelligence import erasure

    claim_erasure = await profile.withdraw_source_claims(db, change.owner, prefix)
    affected_claims = (
        set(claim_erasure.get("claim_ids", ())) if isinstance(claim_erasure, dict) else set()
    )
    summary["claim_fragments_closed"] = (
        claim_erasure.get("fragments_closed", 0) if isinstance(claim_erasure, dict) else 0
    )
    summary["claim_fragments_erased"] = (
        claim_erasure.get("fragments_erased", 0) if isinstance(claim_erasure, dict) else 0
    )
    fields_reported = 0
    if isinstance(claim_erasure, dict) and isinstance(
        claim_erasure.get("generated_text_redacted"), dict
    ):
        fields_reported += int(
            claim_erasure["generated_text_redacted"].get("fields_redacted") or 0
        )
    summary["findings_invalidated"] = await _invalidate_grouped(
        db, change.owner, grouped, change.reason or "来源已撤回"
    )
    # Privacy erase, unlike unlink/correct: purge statement bodies whose only
    # support was erased. Independent claims and other-supported cognition stay.
    # K12: this also clears limitation/scope and returns the affected findings
    # so their frozen copies (L3 snapshots) can be purged below.
    summary["finding_bodies_erased"] = 0
    affected_findings: set[str] = set()
    for kind, ids in grouped.items():
        count, finding_ids = await finding_service.erase_finding_copies(
            db, change.owner, kind, ids
        )
        summary["finding_bodies_erased"] += count
        affected_findings |= finding_ids
    # A Claim projected from an affected Finding carries the same generated
    # text even when the Finding still has other live support (K12). Close and
    # redact those derived fragments too; idempotent if invalidate already did.
    for finding_id in sorted(affected_findings):
        projected = await profile.withdraw_source_claims(
            db, change.owner, f"finding:{finding_id}"
        )
        if isinstance(projected, dict):
            affected_claims |= set(projected.get("claim_ids", ()))
            summary["claim_fragments_closed"] += projected.get("fragments_closed", 0)
            summary["claim_fragments_erased"] += projected.get("fragments_erased", 0)
            if isinstance(projected.get("generated_text_redacted"), dict):
                fields_reported += int(
                    projected["generated_text_redacted"].get("fields_redacted") or 0
                )
    await dependency.invalidate(
        db, change.owner, change.kind, change.source_id, change.reason or "来源已撤回"
    )
    # R06: a plan field can be derived from an intermediate Finding or Claim
    # rather than the raw source node. Propagate the erased node closure, not
    # just the caller's first-level refs.
    from app.services import personal_planning as planning

    field_nodes = {kind: set(ids) for kind, ids in grouped.items()}
    field_nodes.setdefault("finding", set()).update(affected_findings)
    field_nodes.setdefault("claim", set()).update(affected_claims)
    final_redaction = await planning.erase_generated_text(
        db, change.owner, {kind: list(ids) for kind, ids in field_nodes.items() if ids},
    )
    summary["generated_text_redacted"] = {
        **final_redaction,
        "fields_redacted": fields_reported + final_redaction["fields_redacted"],
    }
    # R11: generated interview questions can quote the same erased source.
    from app.services.intelligence import interview_policy

    summary["interview_questions_redacted"] = await interview_policy.erase_generated_questions(
        db, change.owner, field_nodes,
    )
    summary["model_ops_marked"] = await model.forget_source_for_change(
        db, change.owner, change.kind, change.source_id, list(change.refs)
    )
    # K12: the erased text can also live in frozen model inputs and projections.
    summary["job_snapshots"] = await erasure.erase_job_snapshots(
        db, change.owner, affected_findings
    )
    projection_ids = set(affected_claims)
    for ids in grouped.values():
        projection_ids.update(ids)
    if projection_ids:
        await reflection.withdraw_projections(db, change.owner, projection_ids)
    return summary
