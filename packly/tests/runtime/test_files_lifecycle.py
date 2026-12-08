"""File lifecycle: purge of deleted files and orphaned objects (committed
rows, removed afterwards; storage root is a temporary directory)."""

import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from packly.core.storage import LocalFileStorage, object_key, set_storage
from packly.modules.files.lifecycle import ORPHAN_GRACE_S, purge_files
from packly.modules.files.models import Files
from packly.runtime.jobs.registry import REGISTRY
from tests.runtime import test_jobs
from tests.runtime.test_jobs import sessions_for

engine = test_jobs.engine


class _Ctx:
    def __init__(self, engine):
        self.sessions = sessions_for(engine)


async def _blob(storage, key: str, age_s: float = 0) -> None:
    async def one():
        yield b"\x89PNG\r\n\x1a\n data"

    await storage.put(key, one(), 1024)
    if age_s:
        path = storage.root / key
        old = time.time() - age_s
        os.utime(path, (old, old))


@pytest.fixture
async def setup(engine, tmp_path):
    storage = LocalFileStorage(tmp_path)
    set_storage(storage)
    org = uuid.uuid4()
    async with sessions_for(engine)() as s, s.begin():
        await s.execute(
            text(
                "INSERT INTO organizations (id, name, type, verified, created_at, updated_at)"
                " VALUES (:i, :n, 'buyer', false, now(), now())"
            ),
            {"i": org, "n": f"files-{org.hex[:6]}"},
        )
    yield storage, org
    set_storage(None)
    async with sessions_for(engine)() as s, s.begin():
        await s.execute(
            text("DELETE FROM files WHERE organization_id = :o"), {"o": org}
        )
        await s.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": org})


async def _row(engine, org, *, status="active", deleted_days=None) -> uuid.UUID:
    file_id = uuid.uuid4()
    async with sessions_for(engine)() as s, s.begin():
        s.add(
            Files(
                id=file_id,
                organization_id=org,
                filename="a.png",
                content_type="image/png",
                size_bytes=10,
                sha256="0" * 64,
                status=status,
                deleted_at=(
                    datetime.now(UTC) - timedelta(days=deleted_days)
                    if deleted_days is not None
                    else None
                ),
            )
        )
    return file_id


def test_purge_is_a_scheduled_maintenance_kind():
    from packly.runtime.jobs.schedule import SCHEDULES

    assert REGISTRY["files.purge"].queue == "maintenance"
    assert any(s.kind == "files.purge" for s in SCHEDULES)


async def test_purge_removes_deleted_bytes_then_old_rows_and_orphans(engine, setup):
    storage, org = setup
    active = await _row(engine, org)
    recent = await _row(engine, org, status="deleted", deleted_days=0)
    old = await _row(engine, org, status="deleted", deleted_days=31)
    for file_id in (active, recent, old):
        await _blob(storage, object_key(org, file_id), age_s=2 * ORPHAN_GRACE_S)
    orphan_old = object_key(org, uuid.uuid4())
    orphan_new = object_key(org, uuid.uuid4())  # an upload still in progress
    await _blob(storage, orphan_old, age_s=2 * ORPHAN_GRACE_S)
    await _blob(storage, orphan_new)
    part = storage.root / org.hex / f".{uuid.uuid4().hex}.{uuid.uuid4().hex}.part"
    part.write_bytes(b"partial")
    os.utime(part, (time.time() - 2 * ORPHAN_GRACE_S,) * 2)

    result = await purge_files(_Ctx(engine), None)  # type: ignore[arg-type]

    assert await storage.exists(object_key(org, active))
    assert not await storage.exists(object_key(org, recent))
    assert not await storage.exists(object_key(org, old))
    assert not await storage.exists(orphan_old)
    assert await storage.exists(orphan_new)
    assert not part.exists()
    async with sessions_for(engine)() as s:
        left = set(
            (
                await s.scalars(select(Files.id).where(Files.organization_id == org))
            ).all()
        )
    assert left == {active, recent}  # the recent deletion keeps its metadata row
    assert result["orphans"] >= 2

    again = await purge_files(_Ctx(engine), None)  # type: ignore[arg-type]
    assert await storage.exists(object_key(org, active)) and again["rows"] == 0


async def test_purge_never_touches_active_files_of_any_tenant(engine, setup):
    storage, org = setup
    active = await _row(engine, org)
    await _blob(storage, object_key(org, active), age_s=2 * ORPHAN_GRACE_S)
    # The same file id under another organization's prefix is unreachable
    # (no row says it lives there): removed as an orphan, the real one kept.
    misplaced = object_key(uuid.uuid4(), active)
    await _blob(storage, misplaced, age_s=2 * ORPHAN_GRACE_S)
    await purge_files(_Ctx(engine), None)  # type: ignore[arg-type]
    assert await storage.exists(object_key(org, active))
    assert not await storage.exists(misplaced)
