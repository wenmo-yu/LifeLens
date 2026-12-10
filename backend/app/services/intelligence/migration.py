"""M1.4 legacy -> unified-kernel data migration (on a test DB or maintenance window).

Migrates ChatInsight/Citation and their claim ids to the Finding authority while
keeping old IDs and valid historical refs. Idempotent: re-running never creates
duplicate findings or loses evidence. Never touches a live production DB unless
the caller explicitly runs it against one during an authorised maintenance.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_archive import ChatArchiveMessage, ChatInsight, ChatInsightCitation
from app.models.personal_finding import FindingCitation, PersonalFinding, PersonalFindingVersion

PIPELINE = "m1-legacy-migration-1"


def _legacy_identity(row: ChatInsight) -> str:
    # Preserve the old identity as a stable bridge, but namespace it so a
    # migrated finding cannot collide with a native one created from the same span.
    return "legacy:" + row.identity


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def migrate_chat_insights(
    db: AsyncSession, owner: str, *, limit: int = 500
) -> dict:
    rows = (await db.scalars(
        select(ChatInsight)
        .where(ChatInsight.user_id == owner)
        .order_by(ChatInsight.created_at, ChatInsight.id)
        .limit(limit)
    )).all()
    stats = {"insights": len(rows), "created": 0, "reused": 0, "citations": 0, "skipped": 0}
    for row in rows:
        citations = (await db.scalars(
            select(ChatInsightCitation).where(ChatInsightCitation.insight_id == row.id)
        )).all()
        refs = []
        for cite in citations:
            message = await db.get(ChatArchiveMessage, cite.message_id)
            if message is None or message.forgotten:
                continue
            text = message.text
            start, end = int(cite.start), int(cite.end)
            if not (0 <= start < end <= len(text)):
                continue
            from app.services.intelligence.source_refs import span_hash

            refs.append({
                "kind": "chat_message", "source_id": message.id,
                "source_version": message.content_hash,
                "span_start": start, "span_end": end,
                "span_hash": span_hash(text, start, end),
                "subject": cite.subject or "self", "role": cite.role or "support",
            })
        # No fabricated evidence: an insight without a verifiable citation cannot
        # become an authoritative finding. It stays on the legacy read-only table.
        if not refs or any(ref["subject"] != "self" for ref in refs):
            stats["skipped"] += 1
            continue
        existing = await db.scalar(
            select(PersonalFinding).where(
                PersonalFinding.user_id == owner,
                PersonalFinding.identity_key == _legacy_identity(row),
            )
        )
        if existing is None:
            now = _utc(row.created_at)
            finding = PersonalFinding(
                id=str(uuid4()), user_id=owner, identity_key=_legacy_identity(row),
                kind="atomic", current_revision=1,
                status={"needs_review": "needs_review", "confirmed": "confirmed",
                        "rejected": "rejected", "withdrawn": "withdrawn"}.get(
                            row.status, "needs_review"),
                claim_id=row.claim_id, legacy_state=row.status,
                created_at=now, updated_at=now,
            )
            db.add(finding)
            await db.flush()
            from app.services.intelligence.findings import _statement_hash

            statement = row.statement[:2000]
            digest = _statement_hash(statement, row.kind, "assertion")
            db.add(PersonalFindingVersion(
                finding_id=finding.id, revision=1, user_id=owner,
                statement=statement, category=row.kind, modality="assertion",
                stance=row.stance, topic_id=row.topic_id,
                scene_scope=row.scene_scope,
                observed_from=_utc(row.observed_from), observed_to=_utc(row.observed_to),
                date_precision="day", applicability=row.applicability or "unknown",
                valid_from=row.valid_from, valid_to=row.valid_to,
                known_from=now, known_to=None, limitation=row.limitation,
                evidence_revision=row.evidence_revision or 1,
                manifest_hash="|".join(ref["span_hash"] for ref in refs)[:64],
                pipeline_version=PIPELINE, quality_state="self_report",
                status_snapshot=finding.status, statement_hash=digest,
            ))
            for ref in refs:
                db.add(FindingCitation(
                    id=str(uuid4()), user_id=owner, finding_id=finding.id,
                    finding_revision=1,
                    source_kind=ref["kind"], source_id=ref["source_id"],
                    source_version=ref["source_version"],
                    origin_hint=None,
                    span_start=ref["span_start"], span_end=ref["span_end"],
                    span_hash=ref["span_hash"], subject=ref["subject"],
                    role=ref["role"], identity_revision=None,
                    observed_at=_utc(row.observed_from),
                    ref_key=ref["span_hash"], state="active",
                ))
                stats["citations"] += 1
            stats["created"] += 1
        else:
            stats["reused"] += 1
    await db.flush()
    return stats


async def retire_legacy_runs(db: AsyncSession) -> int:
    """M1.4: cancel queued legacy analysis runs; they require reauthorisation.

    Historical runs/shards/attempts stay readable. No legacy shard is dispatched
    after this, so a late result cannot create new cognition through the old path.
    """
    from sqlalchemy import update

    from app.models.chat_archive import ChatAnalysisRun, ChatAnalysisShard

    result = await db.execute(
        update(ChatAnalysisRun)
        .where(ChatAnalysisRun.status.in_(("queued", "running", "dispatched")))
        .values(status="requires_reauthorize", error="m1_unified_kernel_cutover")
    )
    await db.execute(
        update(ChatAnalysisShard)
        .where(ChatAnalysisShard.status.in_(("queued", "leased")))
        .values(status="cancelled", error="m1_unified_kernel_cutover", lease=None)
    )
    await db.flush()
    return result.rowcount or 0


async def _cli() -> None:
    import argparse

    from app.core.database import SessionFactory
    from app.services.intelligence.migration import migrate_chat_insights

    parser = argparse.ArgumentParser(description="Backfill legacy ChatInsight rows into Findings")
    parser.add_argument("--owner", required=True, help="user_id to migrate")
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()
    async with SessionFactory() as db:
        async with db.begin():
            result = await migrate_chat_insights(db, args.owner, limit=args.limit)
        print(result)


if __name__ == "__main__":
    import asyncio

    asyncio.run(_cli())
