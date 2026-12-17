"""Finding creation, reuse and review services (M1.2).

Every cognition producer calls ``create`` with canonical source refs. Identity is
derived from exact evidence (source id/version/span/identity/category/modality),
never from generated text, file names or a run id. Evidence text is never stored
here; citations reference the authoritative domain tables.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.personal_finding import (
    FindingCitation,
    FindingEffect,
    PersonalFinding,
    PersonalFindingVersion,
)
from app.runtime.store import check_write_scope
from app.services.intelligence import source_refs

KINDS = {
    "fact", "self_report", "preference", "reflection", "hypothesis", "intention",
    "experience", "goal", "decision",
}
MODALITIES = {
    "assertion", "negation", "intention", "wish", "conditional",
    "hypothesis", "quotation", "unknown",
}
PIPELINE = "finding-kernel-1"


class FindingError(ValueError):
    pass


def _utc(value: datetime | None = None) -> datetime:
    value = value or datetime.now(UTC)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _statement_hash(statement: str, category: str, modality: str) -> str:
    """Hash the candidate statement only; evidence-set changes use evidence_revision."""
    payload = [statement, category, modality]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()


async def _resolve_refs(
    db: AsyncSession, owner: str, refs: list[dict], *, require_current: bool = False,
) -> tuple[list[dict], str]:
    if not refs or len(refs) > 50:
        raise FindingError("需要 1 到 50 条证据引用")
    resolved = []
    for ref in refs:
        if ref.get("subject") != "self":
            raise FindingError("只有本人证据可以生成认知候选")
        item = await source_refs.resolve(db, owner, ref, require_current=require_current)
        resolved.append(item)
    evidence = []
    for item, ref in zip(resolved, refs, strict=True):
        evidence.append({
            "user_id": owner,
            "finding_id": "",
            "finding_revision": 1,
            "source_kind": item["kind"],
            "source_id": item["source_id"],
            "source_version": item["source_version"],
            "origin_hint": item.get("origin_hint"),
            "span_start": item["span_start"],
            "span_end": item["span_end"],
            "span_hash": item["span_hash"],
            "subject": item["subject"],
            "role": ref.get("role", "support"),
            "identity_revision": item.get("identity_revision"),
            "observed_at": _utc(item["observed_at"]) if item.get("observed_at") else None,
            "ref_key": hashlib.sha256(
                "|".join([
                    item["kind"], item["source_id"], item["source_version"],
                    str(item["span_start"]), str(item["span_end"]), item["span_hash"],
                    ref.get("role", "support"),
                ]).encode()
            ).hexdigest(),
        })
    evidence.sort(key=lambda e: e["ref_key"])
    # Identity must aggregate the WHOLE evidence set (ordered ref_keys), never
    # the loop's last ``item``. Two different evidence combinations must not
    # collapse onto the same finding merely because their last ref matches.
    manifest = "|".join(item["ref_key"] for item in evidence)
    identity = hashlib.sha256(
        json.dumps([
            owner,
            manifest,
            str(refs[0].get("category", "self_report")),
            str(refs[0].get("modality", "assertion")),
        ], ensure_ascii=False).encode()
    ).hexdigest()
    return evidence, identity


async def create(
    db: AsyncSession,
    owner: str,
    *,
    refs: list[dict],
    statement: str,
    category: str = "self_report",
    modality: str = "assertion",
    quality_state: str = "experimental",
    job_id: str | None = None,
    unit_id: str | None = None,
    attempt_id: str | None = None,
    effect_key: str | None = None,
    pipeline_version: str = PIPELINE,
) -> dict:
    """Create or reuse one atomic Finding and record a body-free effect.

    Version semantics are immutable: a version's statement and evidence set never
    change after it is written. A changed statement OR evidence set creates a new
    version and puts the Finding back into ``needs_revalidation`` (a confirmed
    Finding never silently becomes a new fact). An exact replay changes nothing.
    """
    await check_write_scope(db, owner)
    from app.services.intelligence import migration as migration_service

    try:
        await migration_service.require_owner_ready(db, owner)
    except migration_service.OwnerMigrationRequired as exc:
        raise FindingError(str(exc)) from exc
    if category not in KINDS or modality not in MODALITIES:
        raise FindingError("认知类别或模态无效")
    statement = statement.strip()
    if not statement or len(statement) > 2000:
        raise FindingError("候选陈述无效")
    # New findings are always grounded in currently effective sources; migrated
    # historical rows call _resolve_refs directly with require_current=False.
    evidence, identity = await _resolve_refs(db, owner, refs, require_current=True)
    digest = _statement_hash(statement, category, modality)
    manifest_hash = hashlib.sha256(
        "|".join(item["ref_key"] for item in evidence).encode()
    ).hexdigest()
    now = _utc()

    # Idempotency is checked FIRST, before any finding/version/citation is written.
    if effect_key is not None:
        prior = await db.scalar(
            select(FindingEffect).where(
                FindingEffect.user_id == owner, FindingEffect.effect_key == effect_key
            )
        )
        if prior is not None:
            return {
                "finding_id": prior.finding_id, "revision": prior.finding_revision,
                "status": "replayed", "statement": statement, "category": category,
                "modality": modality, "quality_state": quality_state,
                "evidence_revision": 0, "statement_hash": digest, "effect": "replayed",
            }

    existing = await db.scalar(
        select(PersonalFinding).where(
            PersonalFinding.user_id == owner, PersonalFinding.identity_key == identity,
        )
    )
    # A rejected or withdrawn finding is terminal: a later analysis must not
    # resurrect and mutate it. A genuinely new signal needs a new identity.
    if existing is not None and existing.status in ("rejected", "withdrawn", "deleted"):
        raise FindingError("该认知候选已拒绝或撤回，不能再次写入")

    effect = "reused"
    if existing is None:
        existing = PersonalFinding(
            id=str(uuid4()), user_id=owner, identity_key=identity,
            kind="atomic", current_revision=0, status="needs_review",
            created_at=now, updated_at=now,
        )
        db.add(existing)
        await db.flush()
    version = await db.scalar(
        select(PersonalFindingVersion).where(
            PersonalFindingVersion.finding_id == existing.id,
            PersonalFindingVersion.revision == existing.current_revision,
        )
    )
    # Exact replay: statement, category, modality AND evidence manifest unchanged.
    if (
        version is not None
        and version.statement_hash == digest
        and version.manifest_hash == manifest_hash
    ):
        key = effect_key or hashlib.sha256(
            "|".join([owner, existing.id, str(existing.current_revision),
                      "replayed", attempt_id or "manual"]).encode()
        ).hexdigest()
        if await db.scalar(
            select(FindingEffect.id).where(
                FindingEffect.user_id == owner, FindingEffect.effect_key == key
            )
        ) is None:
            db.add(FindingEffect(
                id=str(uuid4()), user_id=owner, job_id=job_id, unit_id=unit_id,
                attempt_id=attempt_id, finding_id=existing.id,
                finding_revision=existing.current_revision, effect_key=key,
                effect="reused", reason_code=None, created_at=now,
            ))
            await db.flush()
        return {
            "finding_id": existing.id, "revision": existing.current_revision,
            "status": existing.status, "statement": version.statement,
            "category": version.category, "modality": version.modality,
            "quality_state": version.quality_state,
            "evidence_revision": version.evidence_revision,
            "statement_hash": version.statement_hash, "effect": "reused",
        }

    # Immutable version: close the current one and append a new revision.
    await db.execute(
        update(PersonalFindingVersion)
        .where(
            PersonalFindingVersion.finding_id == existing.id,
            PersonalFindingVersion.known_to.is_(None),
        )
        .values(known_to=now)
    )
    revision = existing.current_revision + 1
    version = PersonalFindingVersion(
        finding_id=existing.id, revision=revision, user_id=owner,
        statement=statement, category=category, modality=modality,
        stance=None, topic_id=None,
        scene_scope=refs[0].get("scene_scope"),
        observed_from=_utc(evidence[0]["observed_at"]) if evidence[0]["observed_at"] else None,
        observed_to=None,
        date_precision=refs[0].get("date_precision", "unknown"),
        applicability=refs[0].get("applicability", "unknown"),
        valid_from=refs[0].get("valid_from"),
        valid_to=refs[0].get("valid_to"),
        known_from=now, known_to=None,
        limitation=refs[0].get("limitation"),
        evidence_revision=1,
        manifest_hash=manifest_hash,
        pipeline_version=pipeline_version,
        quality_state=quality_state,
        status_snapshot="needs_review",
        statement_hash=digest,
        provenance="model_derived",
    )
    db.add(version)
    # C2 compatibility: a newly created finding with no explicit topic is placed
    # under its declared category via an EXPLICIT TopicMembership. Category is
    # not used as an implicit grouping key at read time; the membership becomes
    # the single organisation authority consumers query.
    if revision == 1:
        from app.models.personal_finding import PersonalTopic, TopicMembership

        topic_id = version.topic_id or str(refs[0].get("category") or "ungrouped")
        if topic_id not in ("ungrouped", ""):
            topic = await db.scalar(
                select(PersonalTopic).where(
                    PersonalTopic.user_id == owner,
                    PersonalTopic.topic_id == topic_id,
                    PersonalTopic.status == "active",
                ).order_by(PersonalTopic.revision.desc()).limit(1)
            )
            if topic is None:
                db.add(PersonalTopic(
                    id=str(uuid4()), user_id=owner, topic_id=topic_id,
                    label=topic_id, aliases=[], semantic_key=None,
                    revision=1, status="active", created_at=now,
                ))
            db.add(TopicMembership(
                id=str(uuid4()), topic_id=topic_id,
                finding_id=existing.id, finding_revision=revision,
                relation="support", stance=None, review_state="pending", revision=1,
            ))
    for item in evidence:
        item["finding_id"] = existing.id
        item["finding_revision"] = revision
        db.add(FindingCitation(id=str(uuid4()), state="active", **item))
    # Entity status and current version status move together. A re-analysis of a
    # confirmed finding requires explicit revalidation, never a silent new fact.
    effect = "created" if revision == 1 else "revised"
    existing.current_revision = revision
    existing.updated_at = now
    existing.status = (
        "needs_review" if revision == 1 else
        "needs_revalidation" if existing.status == "confirmed" else "needs_review"
    )
    version.status_snapshot = existing.status
    key = effect_key or hashlib.sha256(
        "|".join([owner, existing.id, str(revision), effect,
                  attempt_id or "manual"]).encode()
    ).hexdigest()
    db.add(FindingEffect(
        id=str(uuid4()), user_id=owner, job_id=job_id, unit_id=unit_id,
        attempt_id=attempt_id, finding_id=existing.id,
        finding_revision=revision, effect_key=key,
        effect=effect, reason_code=None, created_at=now,
    ))
    # Register the exact source -> finding edge so deletion of a source
    # propagates to the finding and every artifact derived from it.
    from app.services import personal_dependency as dependency

    for item in evidence:
        await dependency.register(
            db, owner, item["source_kind"], item["source_id"],
            item["source_version"], "finding", existing.id, revision, "source_support",
        )
    await db.flush()
    return {
        "finding_id": existing.id, "revision": revision, "status": existing.status,
        "statement": statement, "category": category, "modality": modality,
        "quality_state": quality_state, "evidence_revision": 1,
        "statement_hash": digest, "effect": effect,
    }


async def detail(db: AsyncSession, owner: str, finding_id: str) -> dict:
    row = await db.scalar(
        select(PersonalFinding).where(
            PersonalFinding.id == finding_id, PersonalFinding.user_id == owner
        )
    )
    if row is None:
        raise LookupError("找不到该认知候选")
    version = await db.scalar(
        select(PersonalFindingVersion).where(
            PersonalFindingVersion.finding_id == row.id,
            PersonalFindingVersion.revision == row.current_revision,
        )
    )
    if version is None:
        raise LookupError("认知候选版本不可用")
    citations = await db.scalars(
        select(FindingCitation).where(
            FindingCitation.finding_id == row.id,
            FindingCitation.finding_revision == version.revision,
            FindingCitation.state == "active",
        )
    )
    return {
        "id": row.id,
        "revision": version.revision,
        "status": row.status,
        "statement": version.statement,
        "category": version.category,
        "modality": version.modality,
        "quality_state": version.quality_state,
        "applicability": version.applicability,
        "scene_scope": version.scene_scope,
        "statement_hash": version.statement_hash,
        "evidence_revision": version.evidence_revision,
        "claim_id": row.claim_id,
        "citations": [
            {
                "source_kind": item.source_kind,
                "source_id": item.source_id,
                "source_version": item.source_version,
                "span_start": item.span_start,
                "span_end": item.span_end,
                "span_hash": item.span_hash,
                "role": item.role,
            }
            for item in citations.all()
        ],
    }


async def list_findings(
    db: AsyncSession, owner: str, *, status: str | None = None,
    limit: int = 20, offset: int = 0,
) -> list[dict]:
    query = select(PersonalFinding).where(PersonalFinding.user_id == owner)
    if status:
        query = query.where(PersonalFinding.status == status)
    rows = await db.scalars(
        query.order_by(PersonalFinding.updated_at.desc(), PersonalFinding.id)
        .limit(limit).offset(offset)
    )
    result = []
    for row in rows.all():
        version = await db.scalar(
            select(PersonalFindingVersion).where(
                PersonalFindingVersion.finding_id == row.id,
                PersonalFindingVersion.revision == row.current_revision,
            )
        )
        result.append({
            "id": row.id, "revision": row.current_revision, "status": row.status,
            "statement": version.statement if version else "",
            "category": version.category if version else "",
            "modality": version.modality if version else "assertion",
            "quality_state": version.quality_state if version else "experimental",
            "applicability": version.applicability if version else "unknown",
            "scene_scope": version.scene_scope if version else None,
            "statement_hash": version.statement_hash if version else "",
            "evidence_revision": version.evidence_revision if version else 1,
            "claim_id": row.claim_id,
            "citations": [],
            "updated_at": row.updated_at.isoformat(),
        })
    return result


async def verify_current_citations(
    db: AsyncSession, owner: str, version: PersonalFindingVersion
) -> list[dict]:
    """Re-read every citation from its authoritative source at decision time."""
    rows = await db.scalars(
        select(FindingCitation).where(
            FindingCitation.finding_id == version.finding_id,
            FindingCitation.finding_revision == version.revision,
            FindingCitation.state == "active",
        )
    )
    verified = []
    for citation in rows.all():
        ref = {
            "kind": citation.source_kind,
            "source_id": citation.source_id,
            "source_version": citation.source_version,
            "span_start": citation.span_start,
            "span_end": citation.span_end,
            "span_hash": citation.span_hash,
            "subject": citation.subject,
        }
        resolved = await source_refs.resolve(db, owner, ref)
        if not resolved["quote"].strip():
            raise FindingError("证据引文为空，无法确认")
        verified.append({**resolved, "role": citation.role, "ref_key": citation.ref_key})
    if not verified:
        raise FindingError("认知已失去可核对的证据")
    return verified


async def mark_sources_stale(
    db, owner: str, source_kind: str, refs: list[str], *, reason: str = "来源已修正",
    targets: dict[str, list[tuple[str, str | None]]] | None = None,
) -> int:
    """Correct/reclassify: put current Findings that cite these sources into
    needs-revalidation without rewriting any immutable version.

    ``refs`` are canonical strings ``kind:id[:version]``. Some source ids
    themselves contain ``:`` (e.g. ``interview_id:question_id``), so callers with
    such ids pass explicit ``targets`` = kind -> [(source_id, version)] instead
    of relying on string splitting. Only exact kind/id/version on the *current*
    Finding revision is affected; confirmed Facts are never auto-edited.
    """
    parsed: list[tuple[str, str, str | None]] = []
    if targets is not None:
        for kind, items in targets.items():
            for source_id, version in items:
                parsed.append((kind, source_id, version))
    else:
        for raw in refs:
            parts = str(raw).split(":")
            if len(parts) < 2:
                continue
            parsed.append((parts[0], parts[1], parts[2] if len(parts) > 2 else None))
    if not parsed:
        return 0
    current = (await db.execute(
        select(PersonalFinding.id, PersonalFindingVersion.revision)
        .join(
            PersonalFindingVersion,
            (PersonalFindingVersion.finding_id == PersonalFinding.id)
            & (PersonalFindingVersion.known_to.is_(None)),
        )
        .where(
            PersonalFinding.user_id == owner,
            PersonalFinding.status.in_(("confirmed", "needs_review", "needs_revalidation")),
        )
    )).all()
    affected = 0
    for finding_id, revision in current:
        citations = (await db.scalars(
            select(FindingCitation).where(
                FindingCitation.user_id == owner,
                FindingCitation.finding_id == finding_id,
                FindingCitation.finding_revision == revision,
                FindingCitation.state == "active",
            )
        )).all()
        hit = False
        for cite in citations:
            for kind, sid, version in parsed:
                if cite.source_kind != kind or cite.source_id != sid:
                    continue
                if version is not None and cite.source_version != version:
                    continue
                hit = True
                break
            if hit:
                break
        if not hit:
            continue
        finding = await db.get(PersonalFinding, finding_id, populate_existing=True)
        if finding is not None and finding.status in ("confirmed", "needs_review"):
            finding.status = "needs_revalidation"
            finding.updated_at = _utc()
            affected += 1
    await db.flush()
    return affected


async def invalidate_sources(
    db, owner: str, source_kind: str, source_ids: list[str], reason: str = "来源已失效"
) -> int:
    """Invalidate Findings and their projected Claims when exact sources die.

    A4: the remaining-support test is scoped to the finding's *current revision*
    and to active ``support`` citations, and distinguishes source kind. Old
    revisions, counter/context roles or a same id of a different kind can no
    longer make a current candidate look still-supported.
    """
    from sqlalchemy import update

    if not source_ids:
        return 0
    # R10: historical citations are cleaned for every affected Finding, but
    # only a CURRENT-revision citation may change current status. A v2 that
    # no longer cites the deleted source must not inherit v1's invalidation.
    historical_ids = list((await db.scalars(
        select(FindingCitation.finding_id).where(
            FindingCitation.user_id == owner,
            FindingCitation.source_kind == source_kind,
            FindingCitation.source_id.in_(source_ids),
            FindingCitation.state == "active",
        )
    )).all())
    current_rows = await db.execute(
        select(PersonalFinding.id, PersonalFinding.current_revision).where(
            PersonalFinding.user_id == owner,
            PersonalFinding.id.in_(historical_ids),
            PersonalFinding.id.in_(
                select(FindingCitation.finding_id).where(
                    FindingCitation.user_id == owner,
                    FindingCitation.source_kind == source_kind,
                    FindingCitation.source_id.in_(source_ids),
                    FindingCitation.state == "active",
                    FindingCitation.finding_revision == PersonalFinding.current_revision,
                )
            ),
        )
    )
    finding_rows = list(current_rows.all())
    for finding_id in historical_ids:
        await db.execute(
            update(FindingCitation)
            .where(
                FindingCitation.user_id == owner,
                FindingCitation.finding_id == finding_id,
                FindingCitation.source_kind == source_kind,
                FindingCitation.source_id.in_(source_ids),
                FindingCitation.state == "active",
            )
            .values(state="invalidated")
        )
    for finding_id, current_revision in finding_rows:
        remaining = await db.scalar(
            select(func.count()).where(
                FindingCitation.user_id == owner,
                FindingCitation.finding_id == finding_id,
                FindingCitation.finding_revision == current_revision,
                FindingCitation.role == "support",
                FindingCitation.state == "active",
                # K09: exclude the exact (kind, id) node, not just its id. A
                # same-id citation of a different kind is not "the same source"
                # and must not be counted out of the remaining-support test.
                ~and_(
                    FindingCitation.source_kind == source_kind,
                    FindingCitation.source_id.in_(source_ids),
                ),
            )
        ) or 0
        finding = await db.get(PersonalFinding, finding_id, populate_existing=True)
        if finding is None:
            continue
        finding.updated_at = _utc()
        if remaining:
            # Some support survives: revalidation, not withdrawal. Counter/context
            # loss is handled the same way but never counts as support.
            if finding.status in ("confirmed", "needs_review"):
                finding.status = "needs_revalidation"
        else:
            from app.models.personal_dependency import PersonalDependency
            from app.services import personal_model_adoption as adoption_base
            from app.services import personal_profile as profile

            children = await db.execute(
                select(PersonalDependency.child_kind, PersonalDependency.child_id).where(
                    PersonalDependency.owner_id == owner,
                    PersonalDependency.parent_kind == "finding",
                    PersonalDependency.parent_id == finding_id,
                )
            )
            for kind, identifier in children.all():
                await adoption_base.forget_candidate(
                    db, owner, {"kind": kind, "id": identifier}
                )
            if finding.claim_id:
                await profile.withdraw_source_claims(db, owner, f"finding:{finding_id}")
            finding.status, finding.claim_id = "withdrawn", None
    await db.flush()
    return len(finding_rows)


ERASED_STATEMENT = "[已按隐私请求擦除]"


async def erase_finding_copies(
    db, owner: str, source_kind: str, source_ids: list[str],
) -> tuple[int, set[str]]:
    """Privacy erase (K12): purge EVERY body property derived from a source.

    INV09 / §3.5: a derivation body may retain private content even when OTHER
    legal support exists for the same version - a composite statement cannot be
    proven to exclude the erased text by remaining-citation count. So every
    version that actually cited an erased source is redacted here; versions that
    never cited it (and independent ``manual:`` Claims, which have no Finding at
    all) are untouched. Remaining legal support is used to REBUILD a new
    candidate elsewhere, never to keep the old composite body.

    K12: a statement is not the only generated text. ``limitation`` and
    ``scene_scope`` are free text produced from the same evidence and can carry
    the erased content just as easily, so both are cleared with the statement.
    Citation metadata (hashes, offsets, roles) is kept for audit without raw
    text, and ``statement_hash`` remains an irreversible tombstone.

    Returns the number of version rows actually redacted and the affected
    Finding ids, so the caller can also purge frozen/model copies.
    """
    if not source_ids:
        return 0, set()
    # Every (finding, version) that has ANY citation into an erased source.
    affected = await db.execute(
        select(
            FindingCitation.finding_id, FindingCitation.finding_revision,
        ).where(
            FindingCitation.user_id == owner,
            FindingCitation.source_kind == source_kind,
            FindingCitation.source_id.in_(source_ids),
        ).distinct()
    )
    erased = 0
    finding_ids: set[str] = set()
    for finding_id, revision in affected.all():
        finding_ids.add(finding_id)
        # Idempotent: re-running must still clear a half-redacted row whose
        # statement was rewritten but whose limitation/scope survived an older
        # writer. The OR predicate prevents a no-op WHERE from hiding them.
        result = await db.execute(
            update(PersonalFindingVersion)
            .where(
                PersonalFindingVersion.finding_id == finding_id,
                PersonalFindingVersion.revision == revision,
                or_(
                    PersonalFindingVersion.statement != ERASED_STATEMENT,
                    PersonalFindingVersion.limitation.is_not(None),
                    PersonalFindingVersion.scene_scope.is_not(None),
                ),
            )
            .values(
                statement=ERASED_STATEMENT,
                limitation=None,
                scene_scope=None,
            )
        )
        erased += result.rowcount or 0
    await db.flush()
    return erased, finding_ids


async def erase_finding_bodies(
    db, owner: str, source_kind: str, source_ids: list[str],
) -> int:
    """Backwards-compatible count wrapper around :func:`erase_finding_copies`."""
    erased, _ = await erase_finding_copies(db, owner, source_kind, source_ids)
    return erased


async def proposal_ids(
    db, user_id: str, saved_ids: list[str] | None
) -> list[str]:
    """Stable Finding ids for legacy import-proposal receipts."""
    if not saved_ids:
        return []
    return list((await db.scalars(
        select(PersonalFinding.id).where(
            PersonalFinding.user_id == user_id,
            PersonalFinding.id.in_(saved_ids),
            PersonalFinding.status.notin_(("withdrawn", "deleted")),
        )
    )).all())
