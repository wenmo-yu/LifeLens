"""Read tools for a request with an explicit personal source selection."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID

from app.core.config import get_settings
from app.models.career_documents import CareerDossier
from app.runtime.agent import execution
from app.services import career_documents as career
from app.services import personal_planning as planning
from app.services import personal_profile as profile
from app.services import personal_record as records
from app.services import personal_source_review as review

MAX_SEARCH = 50
MAX_SELECTED = 10
PERSONAL_SELECTION_TTL = timedelta(minutes=15)
_PURPOSE = {"self", "planning", "export"}
SELECTION_FIELDS = {
    "record": "record_ids", "claim": "claim_ids", "goal": "goal_ids",
    "decision": "decision_ids", "career": "career_entry_ids",
}


def _purpose(args: dict, context=None) -> str:
    selection = getattr(context, "personal_selection", None) or {}
    purpose = args.get("purpose", selection.get("purpose", "self"))
    if purpose not in _PURPOSE:
        raise ValueError("未知的选材用途")
    return purpose


def _ids(args: dict, field: str, maximum: int = MAX_SELECTED) -> list[str]:
    values = [str(value) for value in args.get(field, [])]
    if len(values) > maximum or len(set(values)) != len(values):
        raise ValueError("所选来源数量无效或存在重复")
    return values


def _item(
    *,
    source_type: str,
    identifier: str,
    revision: int,
    time_basis: str,
    valid_at: str | None,
    known_at: str | None,
    purpose: str,
    privacy_scope: str,
    excerpt: str,
    label: str,
) -> dict:
    return {
        "source_type": source_type,
        "id": str(identifier),
        "revision": revision,
        "time_basis": time_basis,
        "valid_at": valid_at,
        "known_at": known_at,
        "purpose": purpose,
        "privacy_scope": privacy_scope,
        "source_excerpt": excerpt,
        "label": label,
    }


async def search_personal_sources(db, owner: str, args: dict, _context) -> dict:
    """Local, paginated source recall across the implemented personal domains."""
    query = str(args.get("query") or "").strip().casefold()
    purpose = _purpose(args, _context)
    offset = args.get("offset", 0)
    limit = args.get("limit", 20)
    if (
        not isinstance(offset, int) or offset < 0
        or not isinstance(limit, int) or not 1 <= limit <= MAX_SEARCH
    ):
        raise ValueError("分页参数无效")
    allowed_types = args.get("source_types") or ["record", "claim", "goal", "decision", "career"]
    if not isinstance(allowed_types, list) or any(
        item not in {"record", "claim", "goal", "decision", "career"} for item in allowed_types
    ):
        raise ValueError("来源类型无效")
    since = date.fromisoformat(str(args["since"])) if args.get("since") else None
    until = date.fromisoformat(str(args["until"])) if args.get("until") else None
    if since is not None and until is not None and since > until:
        raise ValueError("起始日期不得晚于结束日期")
    pending = await review.pending_ids(db, owner)
    selection = getattr(_context, "personal_selection", None)
    requested_ids = args.get("ids")
    if requested_ids is not None and (
        not isinstance(requested_ids, list) or len(requested_ids) > 40
        or any(not isinstance(item, str) for item in requested_ids)
    ):
        raise ValueError("来源标识无效")
    wanted = set(requested_ids or []) if requested_ids is not None else None

    items: list[dict] = []
    if "claim" in allowed_types:
        # B307/Z12：按有效区间重叠检索历史陈述，已结束但落在查询窗口内的
        # 偏好也可被发现；无事件日期者按录入日检索并标注 date_basis。
        if selection is None:
            claims = await profile.search_claims_overlapping(db, owner, since, until)
        else:
            claims = await _selected_claims(db, owner, selection, purpose)
        for row in claims:
            if not profile.allows_purpose(row, purpose):
                continue
            basis = "valid" if row.valid_from is not None else "known"
            entry = _item(
                source_type="claim", identifier=row.id, revision=row.revision,
                time_basis=basis,
                valid_at=row.valid_from.isoformat() if row.valid_from else None,
                known_at=row.known_from.isoformat(), purpose=purpose,
                privacy_scope=row.privacy_scope, excerpt=row.excerpt or str(row.value),
                label=row.subject_key,
            )
            entry["valid_to"] = row.valid_to.isoformat() if row.valid_to else None
            entry["_date_matched"] = selection is None  # interval overlap already applied
            items.append(entry)
    if "goal" in allowed_types:
        for row in await planning.list_goals(db, owner):
            items.append(_item(
                source_type="goal", identifier=row.id, revision=row.revision,
                time_basis="valid",
                valid_at=row.target_date.isoformat() if row.target_date else None,
                known_at=row.created_at.isoformat(), purpose=purpose,
                privacy_scope="personal", excerpt=f"{row.title} {row.success_criteria}",
                label="目标",
            ))
    if "decision" in allowed_types:
        for row in await planning.list_decisions(db, owner):
            items.append(_item(
                source_type="decision", identifier=row.id, revision=row.revision,
                time_basis="created", valid_at=None,
                known_at=row.created_at.isoformat(), purpose=purpose,
                privacy_scope="personal", excerpt=f"{row.question} {row.rationale}",
                label="决策",
            ))
    if "career" in allowed_types:
        dossier = career.dossier_view(await db.get(CareerDossier, owner))
        for row in dossier["entries"]:
            items.append(_item(
                source_type="career", identifier=str(row["id"]),
                revision=dossier["revision"], time_basis="period",
                valid_at=row.get("period") or None, known_at=None, purpose=purpose,
                privacy_scope="personal", excerpt=" ".join(row.get("bullets") or []),
                label=str(row.get("title") or "职业条目"),
            ))

    if selection is not None:
        items = [
            item for item in items
            if str(item["id"]) in selection.get(SELECTION_FIELDS[item["source_type"]], [])
        ]
    def matches(item: dict) -> bool:
        if str(item["id"]) in pending.get(item["source_type"], set()):
            return False
        if query and query not in f"{item['label']} {item['source_excerpt']}".casefold():
            return False
        if since is None and until is None:
            return True
        if item.get("_date_matched"):
            return True
        timestamp = item["valid_at"] or item["known_at"]
        try:
            day = date.fromisoformat(timestamp[:10]) if timestamp else None
        except ValueError:
            return False
        return (
            day is not None and (since is None or day >= since) and (until is None or day <= until)
        )

    items = [item for item in items if matches(item)]
    items.sort(key=lambda item: (item["source_type"], item["id"], item["revision"]))
    if wanted is not None:
        # F404：复用选材时只按引用向当前账号重新读取可显示内容。
        items = [item for item in items if item["id"] in wanted]
        total = len(items)
        page = items[offset:offset + limit]
        if "record" in allowed_types and wanted:
            rows, _ = await records.search_records(
                db, owner, "", 0, 50, ids=sorted(wanted),
                excluded=pending.get("record"),
            )
            page.extend(_item(
                source_type="record", identifier=row.id, revision=row.revision,
                time_basis="event",
                valid_at=row.event_date.isoformat() if row.event_date else None,
                known_at=row.recorded_at.isoformat(), purpose=purpose,
                privacy_scope="personal", excerpt=row.body, label="个人记录",
            ) for row in rows if str(row.id) in wanted)
            total += sum(1 for row in rows if str(row.id) in wanted)
    else:
        page = items[offset:offset + limit]
        total = len(items)
        if "record" in allowed_types:
            records_page, record_count = await records.search_records(
                db, owner, query, max(0, offset - total), limit - len(page),
                since=since, until=until,
                ids=selection.get("record_ids", []) if selection is not None else None,
                excluded=pending.get("record"),
            )
            total += record_count
            page.extend(_item(
                source_type="record", identifier=row.id, revision=row.revision,
                time_basis="event",
                valid_at=row.event_date.isoformat() if row.event_date else None,
                known_at=row.recorded_at.isoformat(), purpose=purpose,
                privacy_scope="personal", excerpt=row.body, label="个人记录",
            ) for row in records_page)
    for item in page:
        full = item["source_excerpt"]
        start = 0
        if query:
            start = max(0, full.casefold().find(query) - 60)
        item["source_excerpt"] = ("…" if start else "") + full[start:start + 399]
        item.pop("_date_matched", None)
    next_offset = offset + limit if offset + limit < total else None
    return {
        "items": page, "total": total, "offset": offset,
        "limit": limit, "next_offset": next_offset,
    }


async def list_personal_claims(db, owner: str, args: dict, _context) -> dict:
    """Read explicitly selected confirmed claims with purpose/privacy enforcement."""
    purpose = _purpose(args, _context)
    identifiers = _ids(args, "claim_ids")
    selection = getattr(_context, "personal_selection", None)
    versions = (selection or args).get("claim_versions", {})
    if selection is not None:
        versions = {
            identifier: versions[identifier] for identifier in identifiers if identifier in versions
        }
    claims = await _selected_claims(
        db, owner, {"claim_ids": identifiers, "claim_versions": versions}, purpose,
    )
    return {"claims": [profile.for_context(item).model_dump(mode="json") for item in claims]}


async def _selected_claims(db, owner: str, selection: dict, purpose: str):
    return await profile.selected_claims(
        db, owner, _ids(selection, "claim_ids"), purpose, selection.get("claim_versions"),
    )


async def read_personal_decisions(db, owner: str, args: dict, _context) -> dict:
    selected = set(_ids(args, "decision_ids"))
    await review.require_current(db, owner, "decision", selected)
    result = []
    for row in await planning.list_decisions(db, owner):
        if row.id in selected:
            result.append(row.model_dump(mode="json"))
    if len(result) != len(selected):
        raise LookupError("部分决策已撤回或不属于本人")
    return {"decisions": result}


async def read_career_entries(db, owner: str, args: dict, _context) -> dict:
    selected = set(_ids(args, "career_entry_ids"))
    await review.require_current(db, owner, "career", selected)
    dossier = career.dossier_view(await db.get(CareerDossier, owner))
    result = [row for row in dossier["entries"] if str(row["id"]) in selected]
    if len(result) != len(selected):
        raise LookupError("部分职业条目已撤回或不属于本人")
    return {"career": result, "revision": dossier["revision"]}


async def get_personal_context(db, owner: str, args: dict, _context) -> dict:
    purpose = _purpose(args, _context)
    snapshot: dict = {}
    if "record_ids" in args:
        await review.require_current(db, owner, "record", _ids(args, "record_ids", 5))
        items = [
            await records.read_record(db, owner, str(UUID(identifier)))
            for identifier in _ids(args, "record_ids", 5)
        ]
        snapshot["records"] = [item.model_dump(mode="json") for item in items]
    if "claim_ids" in args:
        snapshot.update(await list_personal_claims(
            db, owner, {**args, "purpose": purpose}, _context,
        ))
    if "goal_ids" in args:
        snapshot.update(await list_personal_goals(db, owner, args, None))
    if "decision_ids" in args:
        snapshot.update(await read_personal_decisions(db, owner, args, None))
    if "career_entry_ids" in args:
        snapshot.update(await read_career_entries(db, owner, args, None))
    if not snapshot:
        raise ValueError("请至少选择一类个人来源")
    return snapshot


async def list_personal_goals(db, owner: str, args: dict, _context) -> dict:
    selected = _ids(args, "goal_ids", 6)
    await review.require_current(db, owner, "goal", selected)
    items = [
        await planning.read_goal(db, owner, str(UUID(identifier)))
        for identifier in selected
    ]
    return {"goals": [item.model_dump(mode="json") for item in items]}


async def get_resource_ledger(db, owner: str, args: dict, _context) -> dict:
    week = date.fromisoformat(args["week"])
    ledger = await planning.week_ledger_summary(db, owner, week)
    return {**ledger, "week_start": week.isoformat()}


async def selection_snapshot(db, owner: str, selection: dict) -> dict:
    selected = {
        field: sorted(selection[field])
        for field in SELECTION_FIELDS.values() if selection.get(field)
    }
    if selection.get("claim_versions"):
        selected.setdefault("claim_ids", [])
        selected["claim_versions"] = selection["claim_versions"]
    snapshot = {}
    if selected:
        snapshot = await get_personal_context(
            db, owner, {**selected, "purpose": selection.get("purpose", "self")}, None,
        )
    if selection.get("ledger_week"):
        snapshot["ledger"] = await get_resource_ledger(
            db, owner, {"week": selection["ledger_week"]}, None,
        )
    if not snapshot:
        raise ValueError("请选择要授权的来源或本周时间安排")
    return snapshot


def agent_target() -> dict:
    settings = get_settings()
    provider, model = execution.resolve_model({}, settings)
    url = urlsplit(settings.ai_base_url or "")
    endpoint = None
    if provider not in {"demo", "scripted"} and url.hostname:
        netloc = url.netloc.rsplit("@", 1)[-1]
        endpoint = url._replace(netloc=netloc, query="", fragment="").geturl()
        model = model or settings.ai_model
    return {"provider": provider, "model": model, "endpoint": endpoint}


def _manifest_refs(selection: dict, snapshot: dict | None = None) -> list[dict]:
    """Exact, ordered refs in the authorization scope; never inferred from a query.

    K22: every entity kind carries the REAL snapshot version (record revision,
    goal/decision revision, dossier revision, ledger revision), not ``None``.
    An authorization therefore names exact versions and later changes retire it.
    """
    versions = selection.get("claim_versions") or {}
    snapshot = snapshot or {}

    def _versions(section: str, key: str = "revision") -> dict[str, str]:
        return {
            str(item.get("id")): str(item.get(key))
            for item in (snapshot.get(section) or [])
            if isinstance(item, dict) and item.get("id") is not None
            and item.get(key) is not None
        }

    entity_versions = {
        "record": _versions("records"),
        "goal": _versions("goals"),
        "decision": _versions("decisions"),
        "claim": {
            str(item.get("id")): str(item.get("version_revision"))
            for item in (snapshot.get("claims") or [])
            if isinstance(item, dict) and item.get("id") is not None
            and item.get("version_revision") is not None
        },
    }
    career_revision = snapshot.get("revision")
    ledger_revision = (snapshot.get("ledger") or {}).get("revision")
    refs = []
    for kind, field in SELECTION_FIELDS.items():
        for identifier in sorted(selection.get(field, [])):
            key = str(identifier)
            version: str | None = None
            if kind == "claim" and key in versions:
                version = str(versions[key])
            elif kind in entity_versions and key in entity_versions[kind]:
                version = entity_versions[kind][key]
            elif kind == "career" and career_revision is not None:
                version = str(career_revision)
            refs.append({"kind": kind, "id": key, "version": version})
    if selection.get("ledger_week") is not None:
        refs.append({
            "kind": "ledger", "id": str(selection["ledger_week"]),
            "version": str(ledger_revision) if ledger_revision is not None else None,
        })
    return refs


async def preview_selection(db, owner: str, selection: dict) -> dict:
    """Freeze a ContextManifest. No model call is made here."""
    snapshot = await selection_snapshot(db, owner, selection)
    target = agent_target()
    budget = selection.get("budget", 4000)
    if not isinstance(budget, int) or not 500 <= budget <= 100_000:
        raise ValueError("上下文预算无效")
    scope = {
        "owner": owner, "purpose": _purpose(selection),
        "source_types": sorted(set(selection.get("source_types", []))),
        "claim_versions": selection.get("claim_versions", {}),
    }
    refs = _manifest_refs(selection, snapshot)
    snapshot_digest = hashlib.sha256(json.dumps(
        snapshot, ensure_ascii=False, sort_keys=True, default=str,
    ).encode("utf-8")).hexdigest()
    manifest = {
        "version": "context-manifest-1",
        "purpose": scope["purpose"],
        "refs": refs,
        "target": target,
        "budget": budget,
        "redaction": "excerpt_truncated_400" if any(
            len(item.get("source_excerpt") or "") >= 400
            for value in snapshot.values() if isinstance(value, list)
            for item in value if isinstance(item, dict)
        ) else "none",
        "snapshot_digest": snapshot_digest,
    }
    serialized = json.dumps(
        [scope, snapshot, target, manifest], ensure_ascii=False, sort_keys=True, default=str,
    )
    return {
        "snapshot": snapshot, "target": target, "manifest": manifest,
        "fingerprint": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
    }


async def selection_fingerprint(db, owner: str, selection: dict) -> str:
    return (await preview_selection(db, owner, selection))["fingerprint"]


async def assert_current_manifest(db, owner: str, selection: dict, fingerprint: str) -> dict:
    """Recheck the exact manifest before dispatch, publication or adoption."""
    current = await preview_selection(db, owner, selection)
    if current["fingerprint"] != fingerprint:
        raise ValueError("授权上下文已变化，请重新预览并授权")
    return current


async def current_selection(db, run) -> bool:
    state = run.payload or {}
    selection = state.get("personal_selection")
    expected = state.get("personal_snapshot")
    if not selection or not expected:
        return False
    created = run.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    if datetime.now(UTC) - created >= PERSONAL_SELECTION_TTL:
        return False
    try:
        return expected == await selection_fingerprint(db, run.user_id, selection)
    except (LookupError, ValueError):
        return False
