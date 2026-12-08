"""Verification reconciliation (TD-12; ``verification.reconcile``, hourly).

Defence in depth: the database proves the grant invariant, and the service
guards what it cannot prove. This job reports, by count and by id only,
anything that should be impossible:

- ``review_grant_unapproved``: a ``review`` grant whose request is not
  ``approved`` (the one rule the database does not prove);
- ``event_seq_duplicate``: an event value used twice in one organization
  across requests and grants;
- ``event_seq_ahead``: an event value above the organization's counter;
- ``flag_mismatch``: a factory whose ``verified`` disagrees with its active
  grant (the CHECKs make this impossible; reported if they were dropped).

It never repairs anything. Results go to the log (ids only) and to the gauge
``packly_verification_reconcile_issues{check}``; an alert on any non-zero
value is documented in ``docs/operations/verification.md``.
"""

import structlog
from sqlalchemy import text

from packly.core import metrics
from packly.runtime.jobs.registry import JobContext, JobPayload, job_kind

log = structlog.get_logger("verification.reconcile")

ISSUES = metrics.gauge(
    "packly_verification_reconcile_issues",
    "Rows found by the last verification reconciliation, per check.",
    ("check",),
)

CHECKS: dict[str, str] = {
    "review_grant_unapproved": (
        "SELECT g.organization_id AS org, g.id AS id FROM verification_grants g"
        " JOIN verification_requests r ON r.id = g.request_id"
        " WHERE g.kind = 'review' AND r.status <> 'approved'"
    ),
    "event_seq_duplicate": (
        "SELECT organization_id AS org, NULL::uuid AS id FROM ("
        "  SELECT organization_id, event_seq AS v FROM verification_requests"
        "   WHERE event_seq IS NOT NULL"
        "  UNION ALL SELECT organization_id, granted_seq FROM verification_grants"
        "  UNION ALL SELECT organization_id, revoked_seq FROM verification_grants"
        "   WHERE revoked_seq IS NOT NULL"
        " ) e GROUP BY organization_id, v HAVING count(*) > 1"
    ),
    "event_seq_ahead": (
        "SELECT o.id AS org, NULL::uuid AS id FROM organizations o WHERE"
        " EXISTS (SELECT 1 FROM verification_requests r WHERE r.organization_id"
        "  = o.id AND r.event_seq > o.verification_seq)"
        " OR EXISTS (SELECT 1 FROM verification_grants g WHERE g.organization_id"
        "  = o.id AND greatest(g.granted_seq, coalesce(g.revoked_seq, 0))"
        "  > o.verification_seq)"
    ),
    "flag_mismatch": (
        "SELECT o.id AS org, NULL::uuid AS id FROM organizations o"
        " WHERE o.type = 'factory' AND o.verified <> EXISTS ("
        "  SELECT 1 FROM verification_grants g WHERE g.organization_id = o.id"
        "  AND g.active AND g.id = o.verification_grant_id)"
    ),
}


class NoPayload(JobPayload):
    pass


async def find_issues(session) -> dict[str, list[tuple[str, str | None]]]:
    found: dict[str, list[tuple[str, str | None]]] = {}
    for check, sql in CHECKS.items():
        rows = (await session.execute(text(sql + " LIMIT 100"))).all()
        found[check] = [(str(r.org), str(r.id) if r.id else None) for r in rows]
    return found


async def reconcile(ctx: JobContext, payload: NoPayload) -> dict:
    async with ctx.sessions() as session:
        found = await find_issues(session)
    for check, rows in found.items():
        ISSUES.set(len(rows), check=check)
        if rows:
            log.error(
                "verification_reconcile_issue",
                check=check,
                count=len(rows),
                organization_ids=[org for org, _ in rows[:20]],
            )
    return {check: len(rows) for check, rows in found.items()}


job_kind(
    "verification.reconcile",
    NoPayload,
    queue="maintenance",
    max_attempts=3,
    timeout_s=120,
    lease_s=300,
)(reconcile)
