"""Operator commands for jobs (Phase 3, Step 3.1, design 8.5).

    python -m packly.cli.jobs list [--status dead] [--limit 50]
    python -m packly.cli.jobs show <job-id>
    python -m packly.cli.jobs requeue <job-id>     # dead -> queued, audited
    python -m packly.cli.jobs cancel <job-id>      # queued -> cancelled,
                                                   # running -> cancel requested

Output never includes payload values beyond ids; error codes are classified
identifiers, never provider text.
"""

import argparse
import asyncio
import sys
import uuid

from sqlalchemy import func, select, update

from packly.core import audit
from packly.core.logging import setup_logging
from packly.runtime.jobs.models import Jobs


async def _list(session, status: str | None, limit: int) -> None:
    query = select(Jobs).order_by(Jobs.created_at.desc()).limit(limit)
    if status:
        query = query.where(Jobs.status == status)
    for job in (await session.scalars(query)).all():
        print(
            job.id,
            job.kind,
            job.status,
            f"{job.attempts}/{job.max_attempts}",
            job.last_error_code or "-",
            job.created_at.isoformat(),
        )


async def requeue(session, job_id: uuid.UUID) -> bool:
    """Dead -> queued with attempts reset; audited. False if not dead."""
    row = (
        await session.execute(
            update(Jobs)
            .where(Jobs.id == job_id, Jobs.status == "dead")
            .values(
                status="queued",
                attempts=0,
                finished_at=None,
                run_at=func.now(),
                cancel_requested=False,
            )
            .returning(Jobs.kind, Jobs.organization_id)
        )
    ).first()
    if row is None:
        return False
    audit.record(
        session,
        action="job.requeued",
        target_type="job",
        target_id=job_id,
        actor_user_id=None,
        organization_id=row.organization_id,
        metadata={"kind": row.kind},
    )
    return True


async def cancel(session, job_id: uuid.UUID) -> str | None:
    """Queued -> cancelled; running -> cancel requested. Audited."""
    job = await session.get(Jobs, job_id, with_for_update=True)
    if job is None or job.status not in ("queued", "running"):
        return None
    if job.status == "queued":
        job.status = "cancelled"
        job.finished_at = func.now()
    job.cancel_requested = True
    audit.record(
        session,
        action="job.cancelled",
        target_type="job",
        target_id=job_id,
        actor_user_id=None,
        organization_id=job.organization_id,
        metadata={"kind": job.kind},
    )
    return job.status


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m packly.cli.jobs")
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list")
    listing.add_argument("--status")
    listing.add_argument("--limit", type=int, default=50)
    for name in ("show", "requeue", "cancel"):
        sub.add_parser(name).add_argument("job_id", type=uuid.UUID)
    args = parser.parse_args(argv)

    from packly.core.db import sessionlocal

    async with sessionlocal() as session, session.begin():
        if args.command == "list":
            await _list(session, args.status, args.limit)
        elif args.command == "show":
            job = await session.get(Jobs, args.job_id)
            if job is None:
                print("not found")
                return 1
            print(
                job.id,
                job.kind,
                job.queue,
                job.status,
                f"attempts={job.attempts}/{job.max_attempts}",
                f"error={job.last_error_code or '-'}",
                f"org={job.organization_id or '-'}",
            )
        elif args.command == "requeue":
            if not await requeue(session, args.job_id):
                print("only a dead job can be requeued")
                return 1
            print("requeued")
        else:
            status = await cancel(session, args.job_id)
            if status is None:
                print("only a queued or running job can be cancelled")
                return 1
            print(status if status == "cancelled" else "cancel requested")
    return 0


if __name__ == "__main__":
    setup_logging("WARNING")
    sys.exit(asyncio.run(main(sys.argv[1:])))
