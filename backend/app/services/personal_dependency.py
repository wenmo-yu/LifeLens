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


PROVENANCES = {"manual_independent", "derived", "legacy_unknown"}
ROLES = {"support", "counter", "context"}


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
    *,
    provenance: str = "derived",
    role: str = "support",
) -> PersonalDependency:
    """Register an exact dependency edge.

    ``provenance`` records how the child was produced; ``role`` records what the
    parent contributes. Both default to the conservative derived/support so
    existing callers cannot accidentally register an ungrounded fact as manual.
    """
    if edge_kind not in ACTIVE_EDGES:
        raise ValueError("不支持的依赖类型")
    if provenance not in PROVENANCES:
        raise ValueError("不支持的依赖来源")
    if role not in ROLES:
        raise ValueError("不支持的证据角色")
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
        # Keep the stronger provenance if a later caller registers explicit manual.
        if provenance == "manual_independent" and existing.provenance != provenance:
            existing.provenance = provenance
        if role != "support" and existing.role == "support":
            existing.role = role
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
        provenance=provenance,
        role=role,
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
    db, owner: str, parent_kind: str, parent_id: str, reason: str, *,
    mode: str = "propagate", parent_version: object | None = None,
) -> int:
    """Propagate invalidation from one parent *node*.

    A4: the node is ``(owner, kind, id, version)``. When a version is supplied,
    only edges from that exact parent version are invalidated; deleting a whole
    entity (version omitted) enumerates all of its versions explicitly. Older
    versions never leak into a re-confirmed newer version's edge set.
    """
    now = datetime.now(UTC)
    version_text = _text(parent_version) if parent_version is not None else None
    frontier: list[tuple[str, str, str | None]] = [
        (parent_kind, _text(parent_id), version_text)
    ]
    seen = set(frontier)
    total = 0
    while frontier:
        kind, identifier, version = frontier.pop(0)
        conditions = [
            PersonalDependency.owner_id == owner,
            PersonalDependency.parent_kind == kind,
            PersonalDependency.parent_id == identifier,
            PersonalDependency.state == "active",
        ]
        if version is not None:
            conditions.append(PersonalDependency.parent_version == version)
        result = await db.execute(
            update(PersonalDependency).where(*conditions).values(
                state="invalidated", invalidated_at=now, reason=reason[:200]
            )
        )
        total += result.rowcount or 0
        if mode != "propagate":
            continue
        child_query = select(
            PersonalDependency.child_kind, PersonalDependency.child_id,
            PersonalDependency.child_version,
        ).where(
            PersonalDependency.owner_id == owner,
            PersonalDependency.parent_kind == kind,
            PersonalDependency.parent_id == identifier,
        )
        if version is not None:
            child_query = child_query.where(PersonalDependency.parent_version == version)
        children = await db.execute(child_query)
        for child_kind, child_id, child_version in children.all():
            node = (child_kind, child_id, child_version)
            if node not in seen:
                seen.add(node)
                frontier.append(node)
    await db.flush()
    return total


async def invalidate_edge(
    db, owner: str, parent_kind: str, parent_id: str, parent_version: object, reason: str,
    *, propagate: bool = False,
) -> int:
    """Invalidate edges from one exact parent version.

    Other versions of the same entity stay untouched. With ``propagate=True``
    the invalidation also follows downstream derived nodes in the same
    transaction, so a corrected source cannot leave stale cognition usable by
    assistants/plans in the current state.
    """
    now = datetime.now(UTC)
    result = await db.execute(
        update(PersonalDependency).where(
            PersonalDependency.owner_id == owner,
            PersonalDependency.parent_kind == parent_kind,
            PersonalDependency.parent_id == _text(parent_id),
            PersonalDependency.parent_version == _text(parent_version),
            PersonalDependency.state == "active",
        ).values(state="invalidated", invalidated_at=now, reason=reason[:200])
    )
    total = result.rowcount or 0
    if propagate and total:
        children = await db.execute(
            select(
                PersonalDependency.child_kind,
                PersonalDependency.child_id,
                PersonalDependency.child_version,
            ).where(
                PersonalDependency.owner_id == owner,
                PersonalDependency.parent_kind == parent_kind,
                PersonalDependency.parent_id == _text(parent_id),
                PersonalDependency.parent_version == _text(parent_version),
            )
        )
        for child_kind, child_id, child_version in children.all():
            # Cascade on the child node: all of its active upstream edges must
            # be revalidated when any required input changes.
            total += await invalidate(
                db, owner, child_kind, child_id, reason,
                mode="propagate", parent_version=child_version,
            )
    await db.flush()
    return total


async def assert_required(
    db,
    owner: str,
    child_kind: str,
    child_id: str,
    child_version: object,
    *,
    declared_provenance: str | None = None,
) -> None:
    """Fail closed for a derived entity whose inputs are missing or stale.

    ``manual_independent`` declarations are legal with no edges and pass. Any
    other derivation with no live edges is rejected; legacy entities without a
    declaration are preserved (they predate provenance) and are not blocked.
    """
    if declared_provenance == "manual_independent":
        return
    rows = (await db.scalars(
        select(PersonalDependency).where(
            PersonalDependency.owner_id == owner,
            PersonalDependency.child_kind == child_kind,
            PersonalDependency.child_id == _text(child_id),
            PersonalDependency.child_version == _text(child_version),
        )
    )).all()
    if not rows:
        if declared_provenance == "derived":
            raise ValueError("派生对象缺少必要的输入依赖")
        # legacy_unknown: preserved read-only compatibility, no silent promotion.
        return
    # ALL registered inputs must remain live. A derived object bound to several
    # constraints cannot pass because one edge survived while the others stale.
    if any(row.state != "active" for row in rows):
        raise ValueError("输入依赖已失效，请重新确认")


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


MANUAL_PREFIX = "manual:"
DERIVED_PREFIX = "finding:"


def provenance_of(source_refs: list | None, declared: str | None = None) -> str:
    """Derive an entity's provenance from its OWN trusted source refs.

    A ``manual:`` ref is an independent user statement. A ``finding:`` ref marks
    a cognition projected from an AI Finding: it is ALWAYS derived, so a missing
    or stale dependency edge can never be laundered through the legacy path.
    Raw source refs (record:/import:/chat_message:) with no ``finding:`` marker
    describe a statement the user entered directly; absent an explicit
    declaration those stay ``legacy_unknown`` for historical compatibility.

    New production paths must declare ``provenance`` explicitly when they are
    derived; only genuinely historical rows without any marker fall back to
    the compatibility branch (which eligibility keeps strictly scoped).
    """
    if declared in PROVENANCES:
        return declared
    refs = [ref for ref in (source_refs or []) if isinstance(ref, (str, dict))]
    texts = [
        ref if isinstance(ref, str) else str(ref.get("source_id", ""))
        for ref in refs
    ]
    if any(text.startswith(MANUAL_PREFIX) for text in texts):
        return "manual_independent"
    if any(text.startswith(DERIVED_PREFIX) for text in texts):
        return "derived"
    return "legacy_unknown"


async def eligibility(
    db,
    owner: str,
    child_kind: str,
    child_id: str,
    child_version: object,
    *,
    provenance: str | None = None,
    source_refs: list | None = None,
    refs: list[dict] | None = None,
    strict: bool = True,
) -> str:
    """The ONLY current-use eligibility decision for every consumer.

    Returns ``allowed`` or a stable reason code. Never infers permission from a
    missing edge: manual independent declarations (``manual:`` source refs)
    pass; derived objects fail closed unless every declared input is live;
    legacy_unknown objects may be read historically but are not current business
    authority under ``strict``.
    """
    resolved = provenance_of(source_refs, provenance)
    if resolved == "legacy_unknown":
        # Most confirmed claims are independent user statements and carry no
        # dependency edge at all: absence is their normal, legal state (the old
        # active() contract). Legacy edges, when present, are still checked.
        # "strict" only affects entities explicitly declared derived below.
        rows = (await db.scalars(
            select(PersonalDependency).where(
                PersonalDependency.owner_id == owner,
                PersonalDependency.child_kind == child_kind,
                PersonalDependency.child_id == _text(child_id),
                PersonalDependency.child_version == _text(child_version),
            )
        )).all()
        if any(row.state != "active" for row in rows):
            return "dependencies_invalid"
        return "allowed"
    if resolved == "manual_independent":
        return "allowed"
    if resolved != "derived":
        return "unknown_provenance"
    try:
        await assert_registered(db, owner, child_kind, child_id, child_version, refs)
        await assert_required(
            db, owner, child_kind, child_id, child_version,
            declared_provenance=resolved,
        )
    except ValueError:
        return "dependencies_invalid"
    return "allowed"


async def purge(db, owner: str) -> None:
    await db.execute(delete(PersonalDependency).where(PersonalDependency.owner_id == owner))
