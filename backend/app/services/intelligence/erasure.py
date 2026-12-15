"""Privacy erasure of frozen and generated copies (K12).

A source erasure reaches every stored copy that actually contains the erased
text. Findings and Claim fragments are handled by their own authorities; this
module covers the copies that previously survived a source erasure:

* L3 synthesis Job snapshots hold the full ``findings`` view (statement,
  limitation, scope) that was frozen for authorisation. The non-text refs and
  digests are kept as audit metadata; every body field of an affected finding
  is replaced with an irreversible tombstone, and an in-flight job is revoked so
  the old manifest can never dispatch or publish.
* Finished jobs keep their body-free receipts and cost accounting, but their
  snapshot text is purged too: an erased body must not reappear by reading history.

Agent runs, legacy model tasks and review projections are revoked by
``personal_model.forget_recoverable_source`` / ``personal_reflection.withdraw_projections``
inside the same caller transaction; this module stores no text of its own.
"""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.intelligence_job import IntelligenceJob, IntelligenceUnit

ERASED_TEXT = "[已按隐私请求擦除]"

# A job in one of these states can still dispatch new work or settle a result.
REVOCABLE_JOB_STATES = ("queued", "running", "paused")
# Units that have not reached a terminal outcome and therefore may still run.
VOIDABLE_UNIT_STATES = ("queued", "paused", "leased")


async def erase_job_snapshots(
    db: AsyncSession, owner: str, finding_ids: set[str],
) -> dict:
    """Purge erased finding bodies from every frozen Job snapshot.

    Returns counts of snapshots touched and in-flight jobs revoked. The unit
    lease/fence is cleared and its status becomes ``superseded``; a worker that
    already holds a lease can no longer pass dispatch/settlement verification,
    while the Attempt cost receipt is still settled by the worker (INV12).
    """
    if not finding_ids:
        return {"jobs": 0, "revoked": 0}
    jobs = list(await db.scalars(
        select(IntelligenceJob).where(IntelligenceJob.user_id == owner)
    ))
    touched = revoked = 0
    for job in jobs:
        snapshot = dict(job.target_snapshot or {})
        view = snapshot.get("synthesis")
        changed = False
        if isinstance(view, dict) and isinstance(view.get("findings"), list):
            cleaned: list = []
            for item in view["findings"]:
                if isinstance(item, dict) and item.get("finding_id") in finding_ids:
                    if (
                        item.get("statement") != ERASED_TEXT
                        or item.get("limitation") is not None
                        or item.get("scope") is not None
                    ):
                        changed = True
                    item = {
                        **item,
                        "statement": ERASED_TEXT,
                        "limitation": None,
                        "scope": None,
                    }
                cleaned.append(item)
            if changed:
                snapshot["synthesis"] = {**view, "findings": cleaned}
        if not changed:
            continue
        job.target_snapshot = snapshot
        touched += 1
        # Only an actually affected job is revoked; unrelated jobs keep going.
        if job.execution_state in REVOCABLE_JOB_STATES:
            job.execution_state = "needs_reauthorize"
            revoked += 1
        await db.execute(
            update(IntelligenceUnit)
            .where(
                IntelligenceUnit.job_id == job.id,
                IntelligenceUnit.user_id == owner,
                IntelligenceUnit.status.in_(VOIDABLE_UNIT_STATES),
            )
            .values(status="superseded", lease_id=None, lease_until=None, fence="")
        )
    await db.flush()
    return {"jobs": touched, "revoked": revoked}
