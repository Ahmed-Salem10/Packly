"""Phase 7.1C-2: the backup coordinator against real concurrent sessions.

``backup`` marker (opt-in, rehearsal container). BT matrix from the
blueprint; BT-1 (round trip), BT-7 (= ST-4), BT-8 (changes after S) and
BT-9 (missing object) live in ``test_backup_restore.py``, BT-12 (watchdog)
in ``test_backup_watchdog.py``. The purge side of the lock protocol is
covered at lock level by PC-1..PC-9 in ``test_files_concurrency.py``; here
the REAL purge runs against a REAL backup in progress.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from packly.cli.backup_restic import NothingSelectable, candidates, choose
from packly.core import advisory_locks
from packly.core.storage import LocalFileStorage, set_storage
from packly.modules.files.lifecycle import ORPHAN_GRACE_S, purge_files
from tests import backup_support as bs

pytestmark = pytest.mark.backup

SRC = "packly_bk_csrc_test"
DST = "packly_bk_cdst_test"
_KEY = "hashtextextended($1, 0)"


@pytest.fixture
async def world(tmp_path: Path):
    storage = tmp_path / "files"
    storage.mkdir()
    await bs.create_source(SRC)
    await bs.drop_database(DST)
    seeded = await bs.seed(SRC, storage)
    set_storage(LocalFileStorage(storage))
    engine = create_async_engine(
        bs.url(SRC).replace("postgresql://", "postgresql+asyncpg://"),
        poolclass=NullPool,
    )
    yield {"tmp": tmp_path, "storage": storage, "seed": seeded, "engine": engine}
    set_storage(None)
    await engine.dispose()
    await bs.drop_database(SRC)
    await bs.drop_database(DST)


class _Ctx:
    def __init__(self, engine: AsyncEngine) -> None:
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)


async def _purge(world: dict[str, Any]) -> dict[str, Any]:
    return await purge_files(_Ctx(world["engine"]), None)  # type: ignore[arg-type]


async def _execute(sql: str, *args: Any) -> None:
    conn = await bs.connect(SRC)
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.close()


async def _mark_deleted(file_id: str, *, days_ago: int = 0) -> None:
    await _execute(
        "UPDATE public.files SET status = 'deleted', "
        "deleted_at = now() - make_interval(days => $2) WHERE id = $1",
        uuid.UUID(file_id),
        days_ago,
    )


async def _lock_free(name: str) -> bool:
    return await bs.lock_free(SRC, name)


async def _wait_for_waiting_backup(timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    conn = await bs.connect(SRC)
    try:
        while time.monotonic() < deadline:
            if await conn.fetchval(
                "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a USING (pid) "
                "WHERE l.locktype = 'advisory' AND NOT l.granted "
                "AND a.application_name LIKE 'packly-backup-%'"
            ):
                return
            await asyncio.sleep(0.1)
    finally:
        await conn.close()
    raise AssertionError("the backup never waited for lock B")


def _copied(work: Path) -> set[str]:
    root = work / "files"
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


# ── BT-2: an object renamed before S whose row commits after S ──
async def test_bt2_a_row_committed_after_s_is_absent_from_manifest_copy_and_restore(
    world,
):
    org = world["seed"].org
    late_id = uuid.uuid4()
    body = os.urandom(2048)
    key = f"{org.hex}/{late_id.hex}"
    (world["storage"] / key).write_bytes(body)  # the rename happened before S

    async def commit_row_after_s(_snapshot: str) -> None:
        conn = await bs.connect(SRC)
        try:
            await conn.execute(
                "INSERT INTO public.files (id, organization_id, filename, content_type, "
                "size_bytes, sha256) VALUES ($1, $2, 'late.bin', 'application/octet-stream', $3, $4)",
                late_id,
                org,
                len(body),
                hashlib.sha256(body).hexdigest(),
            )
        finally:
            await conn.close()

    hooks = bs.Hooks()
    hooks.after_snapshot = commit_row_after_s  # type: ignore[method-assign]
    work = world["tmp"] / "work"
    result = await bs.backup(SRC, world["storage"], work, hooks=hooks)
    assert result.status == "restorable", result
    assert str(late_id) not in {f["id"] for f in bs.manifest(work)["files"]}
    assert key not in _copied(work)
    assert result.counts["files_copied"] == 3
    restored = await bs.restore(DST, world["tmp"] / "restored", from_dir=work)
    assert restored.ok, (restored.reason, restored.problems)
    assert not (world["tmp"] / "restored" / key).exists()
    conn = await bs.connect(DST)
    try:
        assert (
            await conn.fetchval("SELECT count(*) FROM files WHERE id = $1", late_id)
            == 0
        )
    finally:
        await conn.close()


# ── BT-3: temporary and quarantine objects present at S are never copied ──
async def test_bt3_part_and_quarantine_objects_are_never_copied(world):
    org = world["seed"].org
    part = f"{org.hex}/.{uuid.uuid4().hex}.{uuid.uuid4().hex}.part"
    quarantine = f"{org.hex}/{uuid.uuid4().hex}"  # bytes with no row: a quarantine key
    for key in (part, quarantine):
        (world["storage"] / key).write_bytes(os.urandom(512))
    work = world["tmp"] / "work"
    result = await bs.backup(SRC, world["storage"], work)
    assert result.status == "restorable", result
    copied = _copied(work)
    assert copied == {f["key"] for f in world["seed"].files}
    assert part not in copied and quarantine not in copied


# ── BT-4: a delete committed after S while the purge runs during the copy ──
async def test_bt4_purge_during_copy_is_deferred_the_object_copied_then_removed(world):
    victim = world["seed"].files[0]
    gate = bs.Gate()
    hooks = bs.Hooks()
    hooks.before_copy = gate  # type: ignore[method-assign]
    work = world["tmp"] / "work"
    task = asyncio.ensure_future(bs.backup(SRC, world["storage"], work, hooks=hooks))
    await asyncio.wait_for(gate.reached.wait(), 60)
    await _mark_deleted(victim["id"])  # committed after S
    assert await _purge(world) == {"deferred": "backup_running"}
    assert (world["storage"] / victim["key"]).exists()
    gate.release.set()
    result = await asyncio.wait_for(task, 120)
    assert result.status == "restorable", result
    assert victim["key"] in _copied(work)  # active at S: copied
    assert result.counts["files_copied"] == 3
    # After the backup released B, the next purge removes the bytes.
    outcome = await _purge(world)
    assert "deferred" not in outcome, outcome
    assert not (world["storage"] / victim["key"]).exists()


# ── BT-5: lock before snapshot: a deletion commits while the backup waits ──
async def test_bt5_a_deletion_while_the_backup_waits_for_a_purge_is_in_s(world):
    victim = world["seed"].files[1]
    purge_like = await bs.connect(SRC)  # a running purge holds B shared
    try:
        assert await purge_like.fetchval(
            f"SELECT pg_try_advisory_lock_shared({_KEY})", advisory_locks.BACKUP_FILES
        )
        work = world["tmp"] / "work"
        task = asyncio.ensure_future(bs.backup(SRC, world["storage"], work))
        await _wait_for_waiting_backup()
        await _mark_deleted(victim["id"])  # commits while the backup waits for B
    finally:
        await purge_like.close()  # the purge ends: B shared released
    result = await asyncio.wait_for(task, 120)
    assert result.status == "restorable", result
    files = {f["id"] for f in bs.manifest(work)["files"]}
    assert victim["id"] not in files  # S was taken after the deletion
    assert len(files) == 2 and victim["key"] not in _copied(work)


# ── BT-6: the backup waits past lock_timeout ──
async def test_bt6_lock_timeout_fails_closed_holding_nothing(world):
    restic = await bs.init_restic(world["tmp"])
    purge_like = await bs.connect(SRC)
    try:
        assert await purge_like.fetchval(
            f"SELECT pg_try_advisory_lock_shared({_KEY})", advisory_locks.BACKUP_FILES
        )
        result = await bs.backup(
            SRC,
            world["storage"],
            world["tmp"] / "work",
            restic=restic,
            backup_lock_timeout_s=2,
        )
    finally:
        await purge_like.close()
    assert (result.status, result.reason) == ("failed", "backup_lock_timeout")
    for name in (advisory_locks.BACKUP_RUN, advisory_locks.BACKUP_FILES):
        await bs.eventually(lambda n=name: _lock_free(n), what=f"{name} released")
    found, _ = await candidates(restic)
    with pytest.raises(NothingSelectable):
        choose(found)


# ── BT-10: expired-row removal and the orphan sweep wait for the backup ──
async def test_bt10_no_row_removal_or_orphan_sweep_while_the_backup_holds_b(world):
    expired = world["seed"].files[2]
    await _mark_deleted(expired["id"], days_ago=40)  # past the 30-day retention
    orphan = world["storage"] / f"{world['seed'].org.hex}/{uuid.uuid4().hex}"
    orphan.write_bytes(os.urandom(256))
    old = time.time() - ORPHAN_GRACE_S - 600
    os.utime(orphan, (old, old))

    gate = bs.Gate()
    hooks = bs.Hooks()
    hooks.after_snapshot_closed = gate  # type: ignore[method-assign]
    task = asyncio.ensure_future(
        bs.backup(SRC, world["storage"], world["tmp"] / "work", hooks=hooks)
    )
    await asyncio.wait_for(gate.reached.wait(), 60)
    assert await _purge(world) == {"deferred": "backup_running"}
    conn = await bs.connect(SRC)
    try:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM files WHERE id = $1", uuid.UUID(expired["id"])
            )
            == 1
        )
    finally:
        await conn.close()
    assert orphan.exists()
    gate.release.set()
    result = await asyncio.wait_for(task, 120)
    assert result.status == "restorable", result
    outcome = await _purge(world)
    assert "deferred" not in outcome, outcome
    conn = await bs.connect(SRC)
    try:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM files WHERE id = $1", uuid.UUID(expired["id"])
            )
            == 0
        )
    finally:
        await conn.close()
    assert not orphan.exists()


# ── BT-11: a second backup while one runs fails at once ──
async def test_bt11_a_second_backup_while_one_runs_fails(world):
    gate = bs.Gate()
    hooks = bs.Hooks()
    hooks.after_lock = gate  # type: ignore[method-assign]
    first = asyncio.ensure_future(
        bs.backup(SRC, world["storage"], world["tmp"] / "work1", hooks=hooks)
    )
    await asyncio.wait_for(gate.reached.wait(), 60)
    started = time.monotonic()
    second = await bs.backup(SRC, world["storage"], world["tmp"] / "work2")
    assert (second.status, second.reason) == ("failed", "backup_already_running")
    assert time.monotonic() - started < 10  # refused at once, never queued
    gate.release.set()
    assert (await asyncio.wait_for(first, 120)).status == "restorable"
