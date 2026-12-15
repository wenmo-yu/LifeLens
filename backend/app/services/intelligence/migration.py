"""M1.4 legacy -> unified-kernel data migration (test DB or maintenance window).

Migrates ChatInsight/Citation, review history and claim links into the Finding
authority. It is idempotent, paginated by a stable cursor, reuses the kernel's
exact-evidence identity (so a native Finding from the same span is reused, not
duplicated), and never fabricates a citation. Invalid legacy rows are
quarantined on the read-only legacy table and reported, not promoted.

Never run against a live production database without an authorised maintenance
window and a verified backup.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import UUID, uuid4, uuid5

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_archive import (
    ChatArchiveMessage,
    ChatArchiveSession,
    ChatInsight,
    ChatInsightCitation,
)
from app.models.owner_migration import OwnerMigrationState
from app.models.personal_finding import FindingCitation, PersonalFinding, PersonalFindingVersion
from app.models.personal_profile import PersonalClaim

PIPELINE = "m1-legacy-migration-2"
# F9/K27: state rows written by an older step are stale and must be
# recomputed; an owner is only "ready" for the exact current step.
OWNER_STATE_STEP = f"{PIPELINE}:k01-plan-authority-v1"
OWNER_READY = "ready"
OWNER_PENDING = "pending"
OWNER_FAILED = "failed"


class OwnerMigrationRequired(ValueError):
    """New-authority production is fenced until the owner migration is complete."""

    def __init__(self, owner: str, *, status: str, reason: str = ""):
        self.owner = owner
        self.status = status
        self.reason = reason
        super().__init__(
            "账户历史资料迁移尚未完成，当前仅可查看历史；"
            "请先完成维护升级后再使用新的认知写入与模型任务"
        )
NAMESPACE = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
STATUS_MAP = {
    "needs_review": "needs_review",
    "confirmed": "confirmed",
    "rejected": "rejected",
    "withdrawn": "withdrawn",
}


def _utc(value: datetime | str | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _migrated_id(owner: str, legacy_id: str) -> str:
    """Stable old->new ID so historical deep links keep resolving."""
    return str(uuid5(NAMESPACE, f"finding:{owner}:{legacy_id}"))


async def _verified_refs(db: AsyncSession, owner: str, row: ChatInsight) -> list[dict]:
    """Only exact, currently-owned, self-attributed quotes may migrate."""
    from app.services.intelligence.source_refs import span_hash

    refs: list[dict] = []
    for cite in (
        await db.scalars(
            select(ChatInsightCitation).where(ChatInsightCitation.insight_id == row.id)
        )
    ).all():
        message = await db.get(ChatArchiveMessage, cite.message_id)
        if message is None or message.forgotten:
            continue
        session = await db.get(ChatArchiveSession, message.session_id)
        if session is None or session.user_id != owner:
            continue
        if not (session.self_sender and message.sender == session.self_sender):
            continue
        text = message.text
        start, end = int(cite.start), int(cite.end)
        if not (0 <= start < end <= len(text)):
            continue
        refs.append({
            "kind": "chat_message", "source_id": message.id,
            "source_version": message.content_hash,
            "span_start": start, "span_end": end,
            "span_hash": span_hash(text, start, end),
            "subject": "self", "role": cite.role or "support",
            "identity_revision": session.identity_revision,
            "category": row.kind, "modality": "assertion",
        })
    return refs


async def _write_once(
    db: AsyncSession, owner: str, row: ChatInsight, refs: list[dict], *, finding_id: str
) -> str:
    """Write one Finding with version history; reuse the kernel's identity."""
    from app.services.intelligence import findings as kernel

    evidence, identity = await kernel._resolve_refs(db, owner, refs)
    existing = await db.scalar(
        select(PersonalFinding).where(
            PersonalFinding.user_id == owner, PersonalFinding.identity_key == identity
        )
    )
    if existing is not None:
        # Still record the stable mapping in the legacy row's review marker so
        # old deep links resolve to the reused Finding.
        row.migration_state = f"migrated:{existing.id}"
        return existing.id

    claim = await db.get(PersonalClaim, row.claim_id) if row.claim_id else None
    status = STATUS_MAP.get(row.status, "needs_review")
    now = _utc(row.created_at)
    finding = PersonalFinding(
        id=finding_id, user_id=owner, identity_key=identity, kind="atomic",
        current_revision=1, status=status,
        claim_id=claim.id if claim is not None else None,
        legacy_state=f"{row.id}|{row.status}", created_at=now, updated_at=now,
    )
    db.add(finding)
    await db.flush()

    statement = (row.statement or "")[:2000]
    versions: list[tuple[int, str, datetime | None, datetime | None, str]] = [
        (1, statement, now, None, status),
    ]
    # Preserve the legacy review history as immutable prior versions.
    for position, item in enumerate(reversed(list(row.history or [])), start=1):
        if not isinstance(item, dict):
            continue
        versions.append((
            position + 1,
            str(item.get("statement") or statement)[:2000],
            _utc(item.get("known_at")) if item.get("known_at") else now,
            now,
            str(item.get("status") or "superseded"),
        ))
    for revision, text, known_from, known_to, snapshot in versions:
        db.add(PersonalFindingVersion(
            finding_id=finding.id, revision=revision, user_id=owner,
            statement=text, category=row.kind, modality="assertion",
            stance=row.stance, topic_id=row.topic_id, scene_scope=row.scene_scope,
            observed_from=_utc(row.observed_from), observed_to=_utc(row.observed_to),
            date_precision="day", applicability=row.applicability or "unknown",
            valid_from=row.valid_from, valid_to=row.valid_to,
            known_from=known_from, known_to=known_to, limitation=row.limitation,
            evidence_revision=row.evidence_revision or 1,
            manifest_hash="|".join(item["ref_key"] for item in evidence)[:64],
            pipeline_version=PIPELINE, quality_state="self_report",
            status_snapshot=snapshot,
            statement_hash=kernel._statement_hash(text, row.kind, "assertion"),
        ))
    for item in evidence:
        db.add(FindingCitation(
            id=str(uuid4()), user_id=owner, finding_id=finding.id,
            finding_revision=1, source_kind=item["source_kind"],
            source_id=item["source_id"], source_version=item["source_version"],
            origin_hint=item.get("origin_hint"), span_start=item["span_start"],
            span_end=item["span_end"], span_hash=item["span_hash"],
            subject=item["subject"], role=item["role"],
            identity_revision=item.get("identity_revision"),
            observed_at=item.get("observed_at"), ref_key=item["ref_key"],
            state="active",
        ))
    row.migration_state = f"migrated:{finding.id}"
    return finding.id


async def migrate_chat_insights(
    db: AsyncSession, owner: str, *, limit: int = 500, offset: int = 0
) -> dict:
    """Migrate one pagination page; re-running with the same page is a no-op."""
    rows = (await db.scalars(
        select(ChatInsight)
        .where(ChatInsight.user_id == owner)
        .order_by(ChatInsight.created_at, ChatInsight.id)
        .offset(offset).limit(limit)
    )).all()
    stats = {
        "insights": len(rows), "created": 0, "reused": 0,
        "citations": 0, "quarantined": 0, "offset": offset,
    }
    for row in rows:
        refs = await _verified_refs(db, owner, row)
        if not refs:
            # No fabricated evidence: the row stays legacy-only and is marked
            # so its consumers can be blocked explicitly.
            row.migration_state = "m1_quarantined_no_valid_evidence"
            stats["quarantined"] += 1
            continue
        stable_id = _migrated_id(owner, row.id)
        if (row.migration_state or "").startswith("migrated:"):
            stats["reused"] += 1
            continue
        if await db.get(PersonalFinding, stable_id) is not None:
            stats["reused"] += 1
            continue
        finding_id = await _write_once(db, owner, row, refs, finding_id=stable_id)
        if finding_id == stable_id:
            stats["created"] += 1
        else:
            stats["reused"] += 1
        stats["citations"] += len(refs)
    await db.flush()
    return stats


async def migrate_all(
    db: AsyncSession, owner: str, *, batch: int = 500
) -> dict:
    """Page through every legacy insight until exhaustion."""
    total = {
        "insights": 0, "created": 0, "reused": 0,
        "citations": 0, "quarantined": 0, "pages": 0,
    }
    offset = 0
    while True:
        page = await migrate_chat_insights(db, owner, limit=batch, offset=offset)
        total["pages"] += 1
        for key in ("insights", "created", "reused", "citations", "quarantined"):
            total[key] += page[key]
        if page["insights"] < batch:
            break
        offset += batch
    return total


async def reconcile(db: AsyncSession, owner: str) -> dict:
    """Data-integrity report; never changes state."""
    legacy = await db.scalar(
        select(func.count()).where(ChatInsight.user_id == owner)
    )
    migrated = await db.scalar(
        select(func.count()).where(
            PersonalFinding.user_id == owner,
            PersonalFinding.legacy_state.isnot(None),
        )
    )
    quarantined = await db.scalar(
        select(func.count()).where(
            ChatInsight.user_id == owner,
            ChatInsight.migration_state == "m1_quarantined_no_valid_evidence",
        )
    )
    orphan_citations = await db.scalar(
        select(func.count()).where(
            FindingCitation.user_id == owner,
            FindingCitation.state == "active",
        )
    )
    from app.services import personal_planning as planning

    authority = await planning.plan_authority_summary(db, owner)
    return {
        "legacy_insights": int(legacy or 0),
        "migrated_findings": int(migrated or 0),
        "quarantined": int(quarantined or 0),
        "active_citations": int(orphan_citations or 0),
        "balanced": int(legacy or 0) == int(migrated or 0) + int(quarantined or 0),
        # K01/F5 reporting only: legacy plans must be classified before their
        # authority is trusted; this never changes state inside reconcile.
        "plan_authority": authority,
    }


def _owner_view(row: OwnerMigrationState) -> dict:
    return {
        "owner": row.owner_id,
        "step": row.step,
        "status": row.status,
        "ready": row.status == OWNER_READY and row.step == OWNER_STATE_STEP,
        "reason": row.reason or "",
        "report": dict(row.report or {}),
    }


def _owner_summary(row: OwnerMigrationState) -> dict:
    view = _owner_view(row)
    view.pop("report", None)
    return view


async def _compute_owner_state(db: AsyncSession, owner: str) -> dict:
    """Classify an owner from real legacy rows without changing source data."""
    report = await reconcile(db, owner)
    authority = report.get("plan_authority") or {}
    complete = bool(report.get("balanced")) and int(
        authority.get("legacy_unclassified") or 0
    ) == 0
    if complete:
        if report["legacy_insights"] == 0 and int(authority.get("total") or 0) == 0:
            reason = "new_owner_no_legacy"
        else:
            reason = "reconciled"
        status = OWNER_READY
    else:
        status = OWNER_PENDING
        reason = "legacy_migration_incomplete"
    return {"status": status, "reason": reason, "report": report}


async def record_owner_state(
    db: AsyncSession,
    owner: str,
    *,
    status: str,
    reason: str,
    report: dict | None = None,
) -> OwnerMigrationState:
    """Persist the owner-level cutover state; idempotent for the same owner."""
    row = await db.get(OwnerMigrationState, owner, populate_existing=True)
    now = datetime.now(UTC)
    if row is None:
        row = OwnerMigrationState(
            owner_id=owner, step=OWNER_STATE_STEP, status=status,
            reason=(reason or "")[:255], report=report or {},
            created_at=now, updated_at=now,
        )
        db.add(row)
    else:
        row.step = OWNER_STATE_STEP
        row.status = status
        row.reason = (reason or "")[:255]
        if report is not None:
            row.report = report
        row.updated_at = now
    await db.flush()
    return row


async def owner_migration_status(
    db: AsyncSession, owner: str, *, persist: bool = False
) -> dict:
    """Return the owner's current cutover state (read-only unless persist=True).

    * A current ``ready`` row allows production.
    * A current ``pending``/``failed`` row fails closed; only the explicit
      upgrade entry or startup reconciliation can move it forward.
    * No row (or a row from an older step) is classified from real legacy
      rows: a brand-new owner without legacy data becomes ready immediately
      without waiting for any other owner; an owner with unmigrated data must
      run the maintenance upgrade first.
    """
    row = await db.get(OwnerMigrationState, owner, populate_existing=True)
    if row is not None and row.step == OWNER_STATE_STEP:
        if row.status in (OWNER_READY, OWNER_PENDING, OWNER_FAILED):
            return _owner_view(row)
    computed = await _compute_owner_state(db, owner)
    if persist:
        saved = await record_owner_state(
            db, owner, status=computed["status"], reason=computed["reason"],
            report=computed["report"],
        )
        return _owner_view(saved)
    return {
        "owner": owner, "step": OWNER_STATE_STEP,
        "status": computed["status"],
        "ready": computed["status"] == OWNER_READY,
        "reason": computed["reason"], "report": computed["report"],
    }


async def require_owner_ready(
    db: AsyncSession, owner: str, *, persist: bool = True
) -> dict:
    """Fence new-authority production on a non-ready owner (shared gate)."""
    state = await owner_migration_status(db, owner, persist=persist)
    if not state["ready"]:
        raise OwnerMigrationRequired(
            owner, status=state["status"], reason=state["reason"],
        )
    return state


async def reconcile_owner_state(db: AsyncSession, owner: str) -> dict:
    """Startup-safe owner check: persist ready/pending and retire only ready runs."""
    computed = await _compute_owner_state(db, owner)
    row = await record_owner_state(
        db, owner, status=computed["status"], reason=computed["reason"],
        report=computed["report"],
    )
    retired = 0
    if computed["status"] == OWNER_READY:
        retired = await retire_legacy_runs(db, owner)
    return {**_owner_summary(row), "legacy_runs_retired": retired}


async def _owners_with_migration_scope(db: AsyncSession) -> list[str]:
    from app.models.chat_archive import ChatAnalysisRun
    from app.models.personal_planning import PersonalPlan

    owners: set[str] = set()
    queries = (
        select(ChatAnalysisRun.user_id).distinct(),
        select(ChatInsight.user_id).distinct(),
        select(OwnerMigrationState.owner_id).distinct(),
        select(PersonalPlan.user_id).where(PersonalPlan.deleted_at.is_(None)).distinct(),
    )
    for query in queries:
        owners.update(
            owner for owner in (await db.scalars(query)).all() if owner
        )
    return sorted(owners)


async def reconcile_owner_states(db: AsyncSession) -> dict:
    """Check every owner on startup; never migrate or retire ahead of closure.

    Returns owner ids for diagnostics/tests and the legacy-run retirement
    counts. New owners without legacy rows are marked ready in the same pass,
    independently of every other owner.
    """
    owners = await _owners_with_migration_scope(db)
    ready: list[str] = []
    pending: list[str] = []
    retired: dict[str, int] = {}
    for owner in owners:
        result = await reconcile_owner_state(db, owner)
        if result["ready"]:
            ready.append(owner)
        else:
            pending.append(owner)
        if result["legacy_runs_retired"]:
            retired[owner] = result["legacy_runs_retired"]
    return {
        "owners": len(owners),
        "ready": ready,
        "pending": pending,
        "retired": retired,
    }


async def retire_legacy_runs(db: AsyncSession, owner: str | None = None) -> int:
    """Cancel queued legacy analysis runs; they require re-authorisation.

    E2: when ``owner`` is given, only that owner's runs are touched. Never call
    the owner-less form from a startup path - it would retire users whose
    history has not been migrated and reconciled.
    """
    from app.models.chat_archive import ChatAnalysisRun, ChatAnalysisShard

    run_query = update(ChatAnalysisRun).where(
        ChatAnalysisRun.status.in_(("queued", "running", "dispatched"))
    )
    shard_query = update(ChatAnalysisShard).where(
        ChatAnalysisShard.status.in_(("queued", "leased"))
    )
    if owner is not None:
        owned_runs = select(ChatAnalysisRun.id).where(ChatAnalysisRun.user_id == owner)
        run_query = run_query.where(ChatAnalysisRun.user_id == owner)
        shard_query = shard_query.where(ChatAnalysisShard.run_id.in_(owned_runs))
    result = await db.execute(
        run_query.values(status="requires_reauthorize", error="m1_unified_kernel_cutover")
    )
    await db.execute(
        shard_query.values(status="cancelled", error="m1_unified_kernel_cutover", lease=None)
    )
    await db.flush()
    return result.rowcount or 0


async def retire_migrated_owners(db: AsyncSession) -> dict:
    """Startup-safe retirement: only owners whose migration reconciles (E2).

    Unmigrated or failed owners keep their legacy history readable and their
    runs untouched - never hidden, never silently retired, never double-written.
    Kept as the compatibility entry for callers that only need the retired map;
    the startup path should use ``reconcile_owner_states`` so the owner state
    row is persisted for the production gates too.
    """
    report = await reconcile_owner_states(db)
    return report["retired"]


async def run_upgrade(db: AsyncSession, owner: str, *, batch: int = 500) -> dict:
    """One explicit maintenance flow: backfill, verify, then retire old runs.

    Alembic only changes structure. This keeps historical cognition visible:
    the legacy insight reader falls back to ``chat_insights`` until a Finding
    exists, and legacy runs are retired only after reconcile balances.
    """

    migrated = await migrate_all(db, owner, batch=batch)
    from app.services import personal_planning as planning

    # F5/K01: classify legacy plan authority before reporting the owner as
    # reconciled; a plan row with an unprovable authority is quarantined, not
    # silently treated as current.
    plan_authority = await planning.migrate_plan_authority(db, owner)
    report = await reconcile(db, owner)
    authority = report.get("plan_authority") or {}
    complete = bool(report["balanced"]) and int(
        authority.get("legacy_unclassified") or 0
    ) == 0
    if not complete:
        await record_owner_state(
            db, owner, status=OWNER_FAILED,
            reason="reconcile_unbalanced", report=report,
        )
        raise RuntimeError(
            "M1 migration reconcile is not balanced; legacy runs were not retired"
        )
    retired = await retire_legacy_runs(db, owner)
    row = await record_owner_state(
        db, owner, status=OWNER_READY, reason="upgrade_completed", report=report,
    )
    return {
        "migration": migrated,
        "plan_authority": plan_authority,
        "reconcile": report,
        "legacy_runs_retired": retired,
        "owner_state": _owner_summary(row),
    }


async def mark_owner_upgrade_failed(
    db: AsyncSession, owner: str, reason: str
) -> dict:
    """Persist a failed cutover on its own transaction after an upgrade error."""
    report = await reconcile(db, owner)
    row = await record_owner_state(
        db, owner, status=OWNER_FAILED,
        reason=(reason or "upgrade_failed")[:255], report=report,
    )
    return _owner_summary(row)


async def _cli() -> None:
    import argparse

    from app.core.database import SessionFactory

    parser = argparse.ArgumentParser(
        description="Backfill legacy ChatInsight rows into the unified Finding kernel"
    )
    parser.add_argument("--owner", default=None, help="user_id to migrate")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--all", action="store_true", help="page until exhausted")
    parser.add_argument("--reconcile", action="store_true", help="read-only integrity report")
    parser.add_argument("--upgrade", action="store_true",
                        help="run backfill, reconcile and legacy-run retirement in order")
    parser.add_argument("--status", action="store_true",
                        help="show one owner's persisted migration state (read-only)")
    parser.add_argument("--reconcile-owners", action="store_true",
                        help="check every owner state and retire reconciled legacy runs")
    args = parser.parse_args()
    if not args.owner and not args.reconcile_owners:
        parser.error("--owner is required unless --reconcile-owners is used")

    if args.upgrade:
        try:
            async with SessionFactory() as db:
                async with db.begin():
                    result = await run_upgrade(db, args.owner, batch=args.limit)
        except RuntimeError as exc:
            # run_upgrade recorded the failed state inside the rolled-back
            # transaction; persist the maintenance status in its own commit so
            # the owner stays explicitly blocked instead of silently pending.
            async with SessionFactory() as db:
                async with db.begin():
                    state = await mark_owner_upgrade_failed(db, args.owner, str(exc))
            print(json.dumps(state, ensure_ascii=False))
            raise SystemExit(2) from exc
        print(json.dumps(result, ensure_ascii=False))
        return

    async with SessionFactory() as db:
        async with db.begin():
            if args.reconcile_owners:
                result = await reconcile_owner_states(db)
            elif args.status:
                result = await owner_migration_status(db, args.owner, persist=False)
            elif args.reconcile:
                result = await reconcile(db, args.owner)
            elif args.all:
                result = await migrate_all(db, args.owner, batch=args.limit)
            else:
                result = await migrate_chat_insights(
                    db, args.owner, limit=args.limit, offset=args.offset
                )
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    import asyncio

    asyncio.run(_cli())
