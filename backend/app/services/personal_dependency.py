"""Dependency registration and immediate invalidation propagation.

Only references and state live here. Text is read from the owning domain
service after the current gate has been checked.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import delete, select, update

from app.models.personal_dependency import PersonalDependency

ACTIVE_EDGES = {
    "source_support",
    "source_counter",
    "context_only",
    "claim_projection",
    "adopted_target",
    "review_input",
    "artifact_input",
    "analysis_input",
}


def _text(value: object) -> str:
    return str(value)


async def register(
    db,
    owner: str,
    parent_kind: str,
    parent_id: str,
    parent_version: object,
    child_kind: str,
    child_id: str,
    child_version: object,
    edge_kind: str,
) -> PersonalDependency:
    if edge_kind not in ACTIVE_EDGES:
        raise ValueError("不支持的依赖类型")
    existing = await db.scalar(
        select(PersonalDependency).where(
            PersonalDependency.owner_id == owner,
            PersonalDependency.parent_kind == parent_kind,
            PersonalDependency.parent_id == _text(parent_id),
            PersonalDependency.parent_version == _text(parent_version),
            PersonalDependency.child_kind == child_kind,
            PersonalDependency.child_id == _text(child_id),
            PersonalDependency.child_version == _text(child_version),
            PersonalDependency.edge_kind == edge_kind,
        )
    )
    if existing is not None:
        return existing
    row = PersonalDependency(
        id=str(uuid4()),
        owner_id=owner,
        parent_kind=parent_kind,
        parent_id=_text(parent_id),
        parent_version=_text(parent_version),
        child_kind=child_kind,
        child_id=_text(child_id),
        child_version=_text(child_version),
        edge_kind=edge_kind,
        state="active",
        created_at=datetime.now(UTC),
    )
    db.add(row)
    await db.flush()
    return row


async def active(
    db,
    owner: str,
    child_kind: str,
    child_id: str,
    *,
    child_version: object | None = None,
) -> bool:
    """Whether the entity (optionally a specific version) has no stale input edges.

    Version scoping matters: once a user re-confirms and produces a new version,
    invalidation of an older version's edges must not permanently block the new
    version. When no version is given, the newest version's edges are checked.
    """
    query = select(PersonalDependency).where(
        PersonalDependency.owner_id == owner,
        PersonalDependency.child_kind == child_kind,
        PersonalDependency.child_id == _text(child_id),
    )
    rows = (await db.scalars(query)).all()
    if not rows:
        return True
    if child_version is not None:
        wanted = _text(child_version)
        relevant = [row for row in rows if row.child_version == wanted]
        return all(row.state == "active" for row in relevant)
    latest = max(int(row.child_version) for row in rows if str(row.child_version).isdigit())
    relevant = [row for row in rows if str(row.child_version) == str(latest)]
    return all(row.state == "active" for row in relevant)


async def invalidate(
    db, owner: str, parent_kind: str, parent_id: str, reason: str, *, mode: str = "propagate"
) -> int:
    """Mark all current descendants stale in the same transaction."""
    now = datetime.now(UTC)
    frontier = [(parent_kind, _text(parent_id))]
    seen = set(frontier)
    total = 0
    while frontier:
        kind, identifier = frontier.pop(0)
        result = await db.execute(
            update(PersonalDependency)
            .where(
                PersonalDependency.owner_id == owner,
                PersonalDependency.parent_kind == kind,
                PersonalDependency.parent_id == identifier,
                PersonalDependency.state == "active",
            )
            .values(state="invalidated", invalidated_at=now, reason=reason[:200])
        )
        total += result.rowcount or 0
        if mode != "propagate":
            continue
        children = await db.execute(
            select(PersonalDependency.child_kind, PersonalDependency.child_id).where(
                PersonalDependency.owner_id == owner,
                PersonalDependency.parent_kind == kind,
                PersonalDependency.parent_id == identifier,
            )
        )
        for child_kind, child_id in children.all():
            node = (child_kind, child_id)
            if node not in seen:
                seen.add(node)
                frontier.append(node)
    await db.flush()
    return total


async def assert_registered(
    db,
    owner: str,
    child_kind: str,
    child_id: str,
    child_version: object,
    refs: list[dict] | None,
) -> None:
    """Fail closed when an input manifest has no live, exact dependency edge.

    An empty manifest is a manual declaration, not a missing edge; a non-empty
    manifest must match every currently active edge. Deleted/edited sources are
    deliberately not repaired by reviving stale edges.
    """
    if not refs:
        return
    rows = await db.scalars(
        select(PersonalDependency).where(
            PersonalDependency.owner_id == owner,
            PersonalDependency.child_kind == child_kind,
            PersonalDependency.child_id == _text(child_id),
            PersonalDependency.child_version == _text(child_version),
            PersonalDependency.state == "active",
        )
    )
    active = {
        (row.parent_kind, row.parent_id, row.parent_version) for row in rows.all()
    }
    missing = [
        f"{ref['kind']}:{ref['source_id']}:{ref.get('source_version') or ''}"
        for ref in refs
        if (ref["kind"], _text(ref["source_id"]), _text(ref.get("source_version") or ""))
        not in active
    ]
    if missing:
        raise ValueError("依赖边缺失或已失效：" + "、".join(missing[:5]))


async def purge(db, owner: str) -> None:
    await db.execute(delete(PersonalDependency).where(PersonalDependency.owner_id == owner))
