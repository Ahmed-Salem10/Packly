"""File lifecycle (``files.purge``, scheduled hourly).

1. Deleted files: the bytes are removed at the next run; the row (metadata
   only) is kept 30 days for the audit trail, then removed.
2. Orphans: an object with no row (an upload that failed between writing
   the bytes and committing the row) and leftover temporary files are
   removed once older than an hour.

Concurrency (Phase 7.1C, lock protocol in :mod:`packly.core.advisory_locks`):

* the run holds B shared (try): while a backup copies file objects, nothing
  is deleted -- the run is deferred to the next schedule;
* the run holds P exclusive (try): two purges never overlap;
* every object is removed only under its F lock (try), after re-checking its
  row on the same connection: an upload holds F from before its rename to
  its commit, so an object whose row is being written is never removed,
  however long the upload took. An object whose F is busy is skipped.

The locks live on one dedicated connection that is discarded at the end
(never returned to the pool). Idempotent: deleting a missing object is a
no-op.
"""

import time
import uuid
from typing import Any

import anyio
import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from packly.core import advisory_locks as locks
from packly.core.storage import LocalFileStorage, get_storage, object_key
from packly.modules.files.models import Files
from packly.runtime.jobs.registry import JobContext, JobPayload, job_kind

log = structlog.get_logger("files.lifecycle")

DELETED_ROW_RETENTION_DAYS = 30
ORPHAN_GRACE_S = 3600
BATCH = 500

_DELETE_OLD_ROWS = text(
    "DELETE FROM files WHERE status = 'deleted' "
    f"AND deleted_at < now() - interval '{DELETED_ROW_RETENTION_DAYS} days'"
)


class NoPayload(JobPayload):
    pass


async def _try(conn: AsyncConnection, statement, key: str) -> bool:
    return bool(await conn.scalar(statement, {"k": key}))


async def _remove_if(
    conn: AsyncConnection, storage, key: str, file_id: uuid.UUID, *, deleted: bool
) -> bool:
    """Remove ``key`` under F if, re-read now, it is still removable."""
    name = locks.file_object(file_id)
    if not await _try(conn, locks.TRY_LOCK, name):
        return False  # an upload (or another holder) is working on it
    try:
        row = (
            await conn.execute(
                select(Files.organization_id, Files.status).where(Files.id == file_id)
            )
        ).first()
        if deleted:
            removable = row is not None and row.status == "deleted"
        else:  # an orphan: no row says the object lives at this key
            removable = row is None or object_key(row.organization_id, file_id) != key
        if removable:
            await storage.delete(key)
        return removable
    finally:
        await conn.execute(locks.UNLOCK, {"k": name})


def _engine(ctx: JobContext) -> AsyncEngine:
    return ctx.sessions.kw["bind"]


async def purge_files(ctx: JobContext, _payload: NoPayload) -> dict[str, Any]:
    conn = await _engine(ctx).connect()
    try:
        conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
        if not await _try(conn, locks.TRY_LOCK_SHARED, locks.BACKUP_FILES):
            log.info("files_purge_deferred", reason="backup_running")
            return {"deferred": "backup_running"}
        if not await _try(conn, locks.TRY_LOCK, locks.FILES_PURGE):
            log.info("files_purge_already_running")
            return {"deferred": "purge_running"}
        return await _purge(conn)
    finally:
        # Session locks die with the connection: discard it, never pool it.
        # Shielded: a cancelled job must still drop the locks it holds.
        with anyio.CancelScope(shield=True):
            await conn.invalidate()
            await conn.close()


async def _purge(conn: AsyncConnection) -> dict[str, Any]:
    storage = get_storage()
    removed_objects = skipped = 0
    deleted = (
        await conn.execute(
            select(Files.id, Files.organization_id)
            .where(Files.status == "deleted")
            # Newest first: each hourly run covers that hour's deletions,
            # so a backlog of old rows (kept 30 days) never starves them.
            .order_by(Files.deleted_at.desc())
            .limit(BATCH * 10)
        )
    ).all()
    for file_id, org_id in deleted:
        if await _remove_if(
            conn, storage, object_key(org_id, file_id), file_id, deleted=True
        ):
            removed_objects += 1
        else:
            skipped += 1

    rows = (await conn.execute(_DELETE_OLD_ROWS)).rowcount  # type: ignore[attr-defined]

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
        rows_found = (
            await conn.execute(
                select(Files.id, Files.organization_id).where(
                    Files.id.in_([i for _, i in chunk])
                )
            )
        ).all()
        # A key is kept only if it is exactly where its row says it lives.
        known = {object_key(org_id, file_id) for file_id, org_id in rows_found}
        for key, file_id in chunk:
            if key in known:
                continue
            if await _remove_if(conn, storage, key, file_id, deleted=False):
                orphans += 1
            else:
                skipped += 1
    log.info(
        "files_purged",
        objects=removed_objects,
        rows=rows,
        orphans=orphans,
        skipped=skipped,
    )
    return {
        "objects": removed_objects,
        "rows": rows,
        "orphans": orphans,
        "skipped": skipped,
    }


job_kind(
    "files.purge",
    NoPayload,
    queue="maintenance",
    max_attempts=3,
    timeout_s=600,
    lease_s=900,
)(purge_files)
