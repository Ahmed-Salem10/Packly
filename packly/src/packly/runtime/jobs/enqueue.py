"""Transactional enqueue (design 7.2, 8.3 layer 1).

``enqueue`` adds the job to the caller's session and transaction: the job
exists if and only if the business change commits. It never commits.
``NOTIFY`` is sent in the same transaction, so workers wake on commit only.
"""

import json
import uuid
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.logging import current_correlation_id
from packly.core.metrics import JOBS_ENQUEUED
from packly.runtime.jobs.models import MAX_PAYLOAD_BYTES, Jobs
from packly.runtime.jobs.registry import get_kind

NOTIFY_CHANNEL = "packly_jobs"


class PayloadTooLarge(ValueError):
    pass


async def enqueue(
    session: AsyncSession,
    kind: str,
    payload: dict,
    *,
    organization_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    dedupe_key: str | None = None,
    run_at: datetime | None = None,
    priority: int = 100,
) -> uuid.UUID:
    """Queue a job; returns its id (the existing id for a duplicate
    ``dedupe_key``, which is permanent per kind)."""
    spec = get_kind(kind)  # UnknownJobKind for an unregistered kind
    data = spec.payload.model_validate(payload).model_dump(mode="json")
    if len(json.dumps(data).encode()) > MAX_PAYLOAD_BYTES:
        raise PayloadTooLarge(kind)
    if dedupe_key is not None and not 1 <= len(dedupe_key) <= 200:
        raise ValueError("dedupe_key must be 1..200 characters")

    values: dict = {
        "kind": kind,
        "queue": spec.queue,
        "status": "queued",
        "payload": data,
        "dedupe_key": dedupe_key,
        "organization_id": organization_id,
        "actor_user_id": actor_user_id,
        "correlation_id": (current_correlation_id() or "")[:64] or None,
        "priority": priority,
        "max_attempts": spec.max_attempts,
    }
    if run_at is not None:
        values["run_at"] = run_at
    statement = (
        insert(Jobs)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["kind", "dedupe_key"])
        .returning(Jobs.id)
    )
    job_id = (await session.execute(statement)).scalar_one_or_none()
    if job_id is None:  # duplicate dedupe_key: the earlier job stands
        job_id = (
            await session.execute(
                select(Jobs.id).where(Jobs.kind == kind, Jobs.dedupe_key == dedupe_key)
            )
        ).scalar_one()
        return job_id
    await session.execute(
        text("SELECT pg_notify(:channel, :queue)"),
        {"channel": NOTIFY_CHANNEL, "queue": spec.queue},
    )
    JOBS_ENQUEUED.inc(kind=kind, queue=spec.queue)
    return job_id
