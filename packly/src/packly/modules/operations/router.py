"""``/v1/operations/{id}``: the status of a long-running operation.

The operation IS the job row (D3.12). Only kinds registered with
``operation=True`` are visible, only to current members of the job's
organization; every other case (unknown id, system job, another tenant's
job, a non-operation kind, a former member) answers the same 404, so ids
cannot be probed. The payload, the worker, the lease, the correlation id and
unclassified error details are never returned.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.db import get_db
from packly.core.db_errors import is_db_unavailable, service_unavailable
from packly.core.errors import AppError
from packly.modules.identity.deps import CurrentPrincipal
from packly.modules.identity.models import Memberships, MembershipType
from packly.runtime.jobs.models import Jobs
from packly.runtime.jobs.registry import REGISTRY

router = APIRouter(prefix="/v1/operations", tags=["Operations"])
Db = Annotated[AsyncSession, Depends(get_db)]
Responses = dict[int | str, dict[str, Any]]
_404: Responses = {404: {"description": "operation_not_found"}}
_401: Responses = {401: {"description": "unauthorized"}}
_503: Responses = {503: {"description": "service_unavailable"}}

OperationStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
_STATUS: dict[str, OperationStatus] = {
    "queued": "queued",
    "running": "running",
    "succeeded": "succeeded",
    "dead": "failed",
    "cancelled": "cancelled",
}


class OperationProgress(BaseModel):
    done: int | None = None
    total: int | None = None
    stage: str | None = None


class OperationRead(BaseModel):
    id: uuid.UUID
    kind: str
    status: OperationStatus
    cancel_requested: bool
    cancellable: bool
    progress: OperationProgress | None
    result: dict[str, Any] | None
    error_code: str | None
    created_at: datetime
    updated_at: datetime


def _error_code(job: Jobs) -> str | None:
    if job.status != "dead" or not job.last_error_code:
        return None
    # Unclassified failures name a Python exception type: internal detail.
    return (
        "internal_error"
        if job.last_error_code.startswith("unhandled:")
        else job.last_error_code
    )


def _read(job: Jobs, role: MembershipType) -> OperationRead:
    spec = REGISTRY[job.kind]
    progress = job.progress if isinstance(job.progress, dict) else None
    times = [
        t
        for t in (job.finished_at, job.last_error_at, job.started_at, job.created_at)
        if t
    ]
    return OperationRead(
        id=job.id,
        kind=job.kind,
        status=_STATUS[job.status],
        cancel_requested=job.cancel_requested,
        cancellable=(
            spec.cancellable
            and role == MembershipType.owner
            and job.status in ("queued", "running")
            and not job.cancel_requested
        ),
        progress=OperationProgress(**progress) if progress else None,
        result=job.result if job.status == "succeeded" else None,
        error_code=_error_code(job),
        created_at=job.created_at,
        updated_at=max(times),
    )


async def _visible(
    db: AsyncSession, user_id: uuid.UUID, operation_id: uuid.UUID, *, lock: bool = False
) -> tuple[Jobs, MembershipType]:
    operation_kinds = [name for name, k in REGISTRY.items() if k.operation]
    query = (
        select(Jobs, Memberships.role)
        .join(
            Memberships,
            (Memberships.organization_id == Jobs.organization_id)
            & (Memberships.user_id == user_id),
        )
        .where(Jobs.id == operation_id, Jobs.kind.in_(operation_kinds))
    )
    if lock:
        query = query.with_for_update(of=Jobs)
    try:
        row = (await db.execute(query)).first()
    except Exception as exc:
        if is_db_unavailable(exc):
            raise service_unavailable() from None
        raise
    if row is None:
        raise AppError("operation_not_found", "Operation not found.", status=404)
    return row[0], row[1]


@router.get(
    "/{operation_id}", response_model=OperationRead, responses={**_401, **_404, **_503}
)
async def get_operation(
    operation_id: uuid.UUID, response: Response, principal: CurrentPrincipal, db: Db
) -> OperationRead:
    job, role = await _visible(db, principal.user_id, operation_id)
    response.headers["Cache-Control"] = "no-store"
    return _read(job, role)


@router.post(
    "/{operation_id}/cancel",
    response_model=OperationRead,
    status_code=202,
    responses={
        **_401,
        **_404,
        403: {"description": "forbidden: only owners cancel operations"},
        409: {"description": "operation_not_cancellable"},
        **_503,
    },
)
async def cancel_operation(
    operation_id: uuid.UUID, principal: CurrentPrincipal, db: Db
) -> OperationRead:
    """Queued: cancelled now. Running: a cancellation request the handler
    honours at its next checkpoint (cooperative, never a killed transaction)."""
    try:
        job, role = await _visible(db, principal.user_id, operation_id, lock=True)
        if role != MembershipType.owner:
            raise AppError(
                "forbidden", "Only owners can cancel operations.", status=403
            )
        if not REGISTRY[job.kind].cancellable or job.status not in (
            "queued",
            "running",
        ):
            raise AppError(
                "operation_not_cancellable",
                "This operation cannot be cancelled.",
                status=409,
            )
        values: dict[str, Any] = {"cancel_requested": True}
        if job.status == "queued":
            values |= {"status": "cancelled", "finished_at": _now()}
        await db.execute(
            update(Jobs)
            .where(Jobs.id == job.id)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        audit.record(
            db,
            action="job.cancelled",
            target_type="job",
            target_id=job.id,
            actor_user_id=principal.user_id,
            organization_id=job.organization_id,
            metadata={"kind": job.kind},
        )
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    job, role = await _visible(db, principal.user_id, operation_id)
    await db.refresh(job)
    return _read(job, role)


def _now():
    from sqlalchemy import func

    return func.now()
