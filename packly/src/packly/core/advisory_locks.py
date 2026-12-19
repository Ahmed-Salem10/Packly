"""PostgreSQL advisory locks shared by uploads, the file purge and the backup
(Phase 7.1C). One place defines every key, so the three never disagree.

Keys are ``hashtextextended(<name>, 0)`` (64-bit) of a namespaced string:

* **B** ``packly:backup-files`` -- the backup holds it EXCLUSIVE while it
  copies file objects (waiting, bounded by ``lock_timeout``); the purge
  holds it SHARED, try-only, so no object is deleted while a backup copies.
* **P** ``packly:files-purge`` -- the purge holds it exclusive, try-only:
  two purges never overlap.
* **R** ``packly:backup-run`` -- one backup run at a time (try-only).
* **F** ``packly:file-object:<file id>`` -- the upload holds it
  transaction-level from just before the rename to the commit; the purge
  tries it session-level per object and releases it at once.

Fixed order, so no deadlock is possible: purge B -> P -> F (all try, never
wait); backup R (try) -> B; upload F -> the per-organization upload lock.

Session-level locks (B and P, and the purge's F) are taken only on a
dedicated connection that is discarded afterwards (``invalidate``), never on
a pooled connection that could carry a lock to another request.
"""

import uuid

from sqlalchemy import TextClause, text

BACKUP_FILES = "packly:backup-files"
# One backup run at a time (try-only, exclusive): a second run fails at once
# instead of queueing behind the first (BT-11).
BACKUP_RUN = "packly:backup-run"
FILES_PURGE = "packly:files-purge"
_FILE_OBJECT_PREFIX = "packly:file-object:"


def file_object(file_id: uuid.UUID) -> str:
    return _FILE_OBJECT_PREFIX + str(file_id)


_KEY = "hashtextextended(:k, 0)"

XACT_LOCK: TextClause = text(f"SELECT pg_advisory_xact_lock({_KEY})")
TRY_LOCK: TextClause = text(f"SELECT pg_try_advisory_lock({_KEY})")
TRY_LOCK_SHARED: TextClause = text(f"SELECT pg_try_advisory_lock_shared({_KEY})")
UNLOCK: TextClause = text(f"SELECT pg_advisory_unlock({_KEY})")
UNLOCK_SHARED: TextClause = text(f"SELECT pg_advisory_unlock_shared({_KEY})")
LOCK_EXCLUSIVE: TextClause = text(f"SELECT pg_advisory_lock({_KEY})")
