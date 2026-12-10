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

from sqlalchemy import select, update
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


async def _resolve_refs(db: AsyncSession, owner: str, refs: list[dict]) -> tuple[list[dict], str]:
    if not refs or len(refs) > 50:
        raise FindingError("需要 1 到 50 条证据引用")
    resolved = []
    for ref in refs:
        if ref.get("subject") != "self":
            raise FindingError("只有本人证据可以生成认知候选")
        item = await source_refs.resolve(db, owner, ref)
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
    identity = hashlib.sha256(
        "|".join([
            owner,
            item["kind"],
            item["source_id"],
            item["source_version"],
            str(item.get("identity_revision") or ""),
            str(item["span_start"]),
            str(item["span_end"]),
            item["span_hash"],
            str(refs[0].get("category", "self_report")),
            str(refs[0].get("modality", "assertion")),
        ]).encode()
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
    """Create or reuse one atomic Finding and record a body-free effect."""
    await check_write_scope(db, owner)
    if category not in KINDS or modality not in MODALITIES:
        raise FindingError("认知类别或模态无效")
    statement = statement.strip()
    if not statement or len(statement) > 2000:
        raise FindingError("候选陈述无效")
    evidence, identity = await _resolve_refs(db, owner, refs)
    digest = _statement_hash(statement, category, modality)
    now = _utc()
    existing = await db.scalar(
        select(PersonalFinding).where(
            PersonalFinding.user_id == owner,
            PersonalFinding.identity_key == identity,
        )
    )
    effect = "reused"
    if existing is None:
        existing = PersonalFinding(
            id=str(uuid4()), user_id=owner, identity_key=identity,
            kind="atomic", current_revision=1, status="needs_review",
            created_at=now, updated_at=now,
        )
        db.add(existing)
        await db.flush()
        effect = "created"
    version = await db.scalar(
        select(PersonalFindingVersion).where(
            PersonalFindingVersion.finding_id == existing.id,
            PersonalFindingVersion.revision == existing.current_revision,
        )
    )
    if version is None or version.statement_hash != digest:
        # Close the previous current version before writing the new one.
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
            manifest_hash=hashlib.sha256(
                "|".join(item["ref_key"] for item in evidence).encode()
            ).hexdigest(),
            pipeline_version=pipeline_version,
            quality_state=quality_state,
            status_snapshot="needs_review",
            statement_hash=digest,
        )
        db.add(version)
        existing.current_revision = revision
        existing.updated_at = now
        for item in evidence:
            item["finding_id"] = existing.id
            item["finding_revision"] = revision
            db.add(FindingCitation(id=str(uuid4()), state="active", **item))
        effect = "revised" if effect != "created" else "created"
        await db.flush()
    else:
        # Identical replay: add evidence edges that are not present yet.
        current_keys = set(
            await db.scalars(
                select(FindingCitation.ref_key).where(
                    FindingCitation.finding_id == existing.id,
                    FindingCitation.finding_revision == version.revision,
                )
            )
        )
        for item in evidence:
            if item["ref_key"] in current_keys:
                continue
            item["finding_id"] = existing.id
            item["finding_revision"] = version.revision
            db.add(FindingCitation(id=str(uuid4()), state="active", **item))
            version.evidence_revision += 1
            effect = "evidence_added"
        await db.flush()
    key = effect_key or hashlib.sha256(
        "|".join([
            owner, existing.id, str(existing.current_revision),
            effect, attempt_id or "manual",
        ]).encode()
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
            effect=effect, reason_code=None, created_at=now,
        ))
        await db.flush()
    return {
        "finding_id": existing.id,
        "revision": existing.current_revision,
        "status": existing.status,
        "statement": version.statement,
        "category": version.category,
        "modality": version.modality,
        "quality_state": version.quality_state,
        "evidence_revision": version.evidence_revision,
        "statement_hash": version.statement_hash,
        "effect": effect,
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
            "quality_state": version.quality_state if version else "",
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
