"""File lifecycle (``files.purge``, scheduled hourly).

1. Deleted files: the bytes are removed at the next run; the row (metadata
   only) is kept 30 days for the audit trail, then removed.
2. Orphans: an object with no row (an upload that crashed between writing
   the bytes and committing the row) and leftover temporary files are
   removed once older than an hour, so an upload in progress is never
   touched.

Idempotent: deleting a missing object is a no-op, so a retried or
concurrently running purge is safe.
"""

import time
import uuid
from typing import Any

import structlog
from sqlalchemy import delete, select, text

from packly.core.storage import LocalFileStorage, get_storage, object_key
from packly.modules.files.models import Files
from packly.runtime.jobs.registry import JobContext, JobPayload, job_kind

log = structlog.get_logger("files.lifecycle")

DELETED_ROW_RETENTION_DAYS = 30
ORPHAN_GRACE_S = 3600
BATCH = 500


class NoPayload(JobPayload):
    pass


async def purge_files(ctx: JobContext, _payload: NoPayload) -> dict[str, Any]:
    storage = get_storage()
    removed_objects = 0
    async with ctx.sessions() as session:
        deleted = (
            await session.execute(
                select(Files.id, Files.organization_id)
                .where(Files.status == "deleted")
                # Newest first: each hourly run covers that hour's deletions,
                # so a backlog of old rows (kept 30 days) never starves them.
                .order_by(Files.deleted_at.desc())
                .limit(BATCH * 10)
            )
        ).all()
    for file_id, org_id in deleted:
        await storage.delete(object_key(org_id, file_id))
        removed_objects += 1

    async with ctx.sessions() as session, session.begin():
        rows = (
            await session.execute(
                delete(Files).where(
                    Files.status == "deleted",
                    Files.deleted_at
                    < text(f"now() - interval '{DELETED_ROW_RETENTION_DAYS} days'"),
                )
            )
        ).rowcount  # type: ignore[attr-defined]

    orphans = 0
    cutoff = time.time() - ORPHAN_GRACE_S
    candidates: list[tuple[str, uuid.UUID]] = []
    async for key, mtime in storage.keys():
        if mtime > cutoff:
            continue
        if key.endswith(".part"):
            if isinstance(storage, LocalFileStorage):
                await storage.delete_any(key)
                orphans += 1
            continue
        candidates.append((key, uuid.UUID(key.split("/", 1)[1])))
    for start in range(0, len(candidates), BATCH):
        chunk = candidates[start : start + BATCH]
        async with ctx.sessions() as session:
            rows_found = (
                await session.execute(
                    select(Files.id, Files.organization_id).where(
                        Files.id.in_([i for _, i in chunk])
                    )
                )
            ).all()
        # A key is kept only if it is exactly where its row says it lives.
        known = {object_key(org_id, file_id) for file_id, org_id in rows_found}
        for key, _file_id in chunk:
            if key not in known:
                await storage.delete(key)
                orphans += 1
    log.info("files_purged", objects=removed_objects, rows=rows, orphans=orphans)
    return {"objects": removed_objects, "rows": rows, "orphans": orphans}


job_kind(
    "files.purge",
    NoPayload,
    queue="maintenance",
    max_attempts=3,
    timeout_s=600,
    lease_s=900,
)(purge_files)
