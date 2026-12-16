"""Apply explicitly approved candidates through each domain's write service."""

import hashlib
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.career_documents import CareerDossier
from app.schemas.career_documents import DossierEntry, DossierWrite
from app.schemas.personal_model import ExtractClaimEdit, ExtractEdit, ExtractedItem
from app.schemas.personal_planning import DecisionInput, GoalInput
from app.schemas.personal_record import RecordInput
from app.schemas.personal_week import WeekCapacity
from app.security.auth import Principal
from app.services import career_documents as career
from app.services import personal_planning as planning
from app.services import personal_profile as profile
from app.services import personal_record as records
from app.services import personal_text_provenance as text_provenance
from app.services import personal_week as weeks


def _candidate_key(owner: str, source: str, candidate: ExtractedItem, entry: ExtractEdit):
    digest = hashlib.sha256((candidate.quote + "\n" + entry.model_dump_json(
        exclude={"index"},
    )).encode()).hexdigest()
    identity = f"lifelens:proposal:{owner}:{source}:{candidate.kind}:{digest}"
    return str(uuid5(NAMESPACE_URL, identity))


def _saved(kind: str, identifier: str) -> dict:
    return {"kind": kind, "id": identifier, "approval_status": "confirmed"}


async def apply_candidate(
    db: AsyncSession, actor: Principal, source: str, candidate: ExtractedItem, entry: ExtractEdit,
) -> dict:
    owner = actor.user_id
    text = entry.text.strip()
    if not text:
        raise ValueError("请填入要保留的候选文字")
    key = _candidate_key(owner, source, candidate, entry)
    kind = candidate.kind
    if kind in {"preference", "reflection"}:
        metadata = entry.claim or ExtractClaimEdit()
        fields = metadata.model_dump(exclude={"kind", "subject_key"})
        item = await profile.create_claim(db, owner, {
            **fields,
            "subject_key": metadata.subject_key or f"custom.ai.{kind}",
            "kind": metadata.kind or kind,
            "value": {"text": text, "source_quote": candidate.quote},
            "source_refs": [source],
        }, approved=True, request_key=key)
        return _saved("claim", item.id)
    if entry.claim is not None:
        raise ValueError("只有保存到个人档案的候选可以设置陈述用途")
    if kind == "event":
        record = await records.create_record(
            db, owner, key, RecordInput(body=text, event_date=entry.event_date),
        )
        return _saved(kind, str(record.id))
    if kind == "goal":
        goal = await planning.create_goal(db, owner, GoalInput(
            request_key=key, title=text, domain="personal", priority=1,
            target_date=entry.event_date,
        ))
        source_ref = await text_provenance.candidate_source_ref(db, owner, source)
        if source_ref is not None:
            await planning.set_generated_fields(db, owner, "goal", goal.id, {
                "title": text_provenance.field_entry([source_ref], origin="model_derived"),
            })
        return _saved(kind, goal.id)
    if kind == "decision":
        decision = await planning.create_decision(db, owner, DecisionInput(
            request_key=key, question=text, options=entry.decision_options,
        ))
        source_ref = await text_provenance.candidate_source_ref(db, owner, source)
        if source_ref is not None:
            await planning.set_generated_fields(db, owner, "decision", decision.id, {
                "question": text_provenance.field_entry([source_ref], origin="model_derived"),
            })
        return _saved(kind, decision.id)
    if kind == "career":
        if entry.career_section is None or not entry.career_title:
            raise ValueError("请明确职业条目的类别和标题")
        current = career.dossier_view(await db.get(CareerDossier, owner))
        if not any(item["id"] == key for item in current["entries"]):
            await career.write_dossier(db, actor, DossierWrite(
                expected_revision=current["revision"], basic_info=current["basic_info"],
                entries=[*current["entries"], DossierEntry(
                    id=key, section=entry.career_section, title=entry.career_title, bullets=[text],
                )],
                section_states={
                    name: state for name, state in current["section_states"].items()
                    if name != entry.career_section
                },
            ))
        return _saved(kind, key)
    if entry.week is None or entry.capacity_minutes is None:
        raise ValueError("请确认容量分钟数和生效周")
    snapshot = await weeks.read_week(db, owner, entry.week)
    goal = (entry.week_goal or snapshot.goal or "").strip()
    zone = snapshot.time_zone or entry.time_zone
    if not goal or not zone:
        raise ValueError("请填写该周的目标和时区")
    record = await records.create_record(db, owner, key, RecordInput(body=text))
    await db.flush()
    await weeks.set_capacity(db, owner, entry.week, WeekCapacity(
        revision=snapshot.revision, time_zone=zone, goal=goal,
        capacity_minutes=entry.capacity_minutes, source_record_id=record.id,
    ))
    return _saved("capacity_source", str(record.id))


async def forget_candidate(db: AsyncSession, owner: str, target: dict) -> None:
    kind, identifier = target["kind"], target["id"]
    try:
        if kind in {"event", "capacity_source"}:
            record = await records.read_record(db, owner, identifier)
            await records.forget_record(db, owner, identifier, record.revision)
        elif kind == "goal":
            goal = await planning.read_goal(db, owner, identifier)
            await planning.forget_goal(db, owner, identifier, goal.revision)
        elif kind == "decision":
            owned = {item.id: item for item in await planning.list_decisions(db, owner)}
            if identifier in owned:
                await planning.forget_decision(db, owner, identifier, owned[identifier].revision)
        elif kind == "career":
            current = career.dossier_view(await db.get(CareerDossier, owner))
            remaining = [item for item in current["entries"] if item["id"] != identifier]
            if len(remaining) < len(current["entries"]):
                actor = Principal(user_id=owner, token_id=None, scopes=())
                await career.write_dossier(db, actor, DossierWrite(
                    expected_revision=current["revision"], basic_info=current["basic_info"],
                    entries=remaining, section_states={
                        section: state for section, state in current["section_states"].items()
                        if state == "none"
                    },
                ))
    except LookupError:
        # A user can already have removed a derived item independently.
        return
