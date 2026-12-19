"""Phase 7.1C-2: the backup watchdog and the snapshot's effect on VACUUM.

``backup`` marker (opt-in, rehearsal container). WD-1..WD-6 and VAC-1/VAC-2
from the blueprint (BT-12 is WD-1). The watchdog value in these tests is a
few seconds; the production value (4 h) stays PROVISIONAL until staging
measures a real backup.
"""

from __future__ import annotations

import asyncio
import os
import re
import signal
import sys
import time
from pathlib import Path
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from packly.cli.backup_restic import (
    DATA_TAG,
    NothingSelectable,
    Restic,
    candidates,
    choose,
)
from packly.core import advisory_locks
from packly.core.storage import LocalFileStorage, set_storage
from packly.modules.files.lifecycle import purge_files
from tests import backup_support as bs

pytestmark = pytest.mark.backup

SRC = "packly_bk_wsrc_test"
B, R = advisory_locks.BACKUP_FILES, advisory_locks.BACKUP_RUN


@pytest.fixture
async def world(tmp_path: Path):
    storage = tmp_path / "files"
    storage.mkdir()
    await bs.create_source(SRC)
    seeded = await bs.seed(SRC, storage)
    yield {"tmp": tmp_path, "storage": storage, "seed": seeded}
    await _terminate("packly-backup-%")  # nothing may outlive a test
    await bs.drop_database(SRC)


async def _terminate(pattern: str) -> None:
    conn = await bs.admin()
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE application_name LIKE $1",
            pattern,
        )
    finally:
        await conn.close()


async def _sessions(pattern: str) -> int:
    conn = await bs.admin()
    try:
        return int(
            await conn.fetchval(
                "SELECT count(*) FROM pg_stat_activity WHERE application_name LIKE $1",
                pattern,
            )
        )
    finally:
        await conn.close()


async def _no_backup_left() -> None:
    """Every backup session (coordinator, canonical COPY, pg_dump) is gone
    and both R and B are free."""

    async def gone() -> bool:
        return await _sessions("packly-backup-%") == 0

    await bs.eventually(gone, what="the backup's sessions to end")
    for name in (R, B):
        await bs.eventually(
            lambda n=name: bs.lock_free(SRC, n), what=f"{name} released"
        )


async def _block_probe_table() -> asyncpg.Connection:
    """An open transaction holding ACCESS EXCLUSIVE on bk_probe: pg_dump (and
    the canonical COPY) wait for it."""
    blocker = await bs.connect(SRC)
    await blocker.execute("BEGIN")
    await blocker.execute("LOCK TABLE public.bk_probe IN ACCESS EXCLUSIVE MODE")
    return blocker


async def _nothing_selectable(restic: Restic) -> None:
    found, _ = await candidates(restic)
    with pytest.raises(NothingSelectable):
        choose(found)


async def _purge_is_not_deferred(storage: Path) -> None:
    set_storage(LocalFileStorage(storage))
    engine = create_async_engine(
        bs.url(SRC).replace("postgresql://", "postgresql+asyncpg://"),
        poolclass=NullPool,
    )
    try:

        class _Ctx:
            sessions = async_sessionmaker(engine, expire_on_commit=False)

        outcome = await purge_files(_Ctx(), None)  # type: ignore[arg-type]
        assert "deferred" not in outcome, outcome
    finally:
        set_storage(None)
        await engine.dispose()


# ── WD-1 (= BT-12): pg_dump blocked by a lock; the watchdog fires ──
async def test_wd1_watchdog_with_pg_dump_blocked_releases_everything(world):
    restic = await bs.init_restic(world["tmp"])
    blocker = await _block_probe_table()
    try:
        result = await bs.backup(
            SRC, world["storage"], world["tmp"] / "work", restic=restic, watchdog_s=8
        )
        assert (result.status, result.reason) == (
            "failed",
            "watchdog_fired_during_dump",
        )
        await _no_backup_left()  # pg_dump's backend too, though it still waited
        await _nothing_selectable(restic)
    finally:
        await blocker.close()
    await _purge_is_not_deferred(world["storage"])


# ── WD-2: --lock-wait-timeout expires before the watchdog ──
async def test_wd2_lock_wait_timeout_fails_without_the_watchdog(world):
    blocker = await _block_probe_table()
    started = time.monotonic()
    try:
        result = await bs.backup(
            SRC, world["storage"], world["tmp"] / "work", lock_wait_s=2, watchdog_s=120
        )
    finally:
        await blocker.close()
    assert result.status == "failed"
    # pg_dump's --lock-wait-timeout or the coordinator's own lock_timeout
    # (both 2 s) ends the run, whichever hits first: never the watchdog.
    assert result.reason in {"pg_dump_failed", "LockNotAvailableError_during_dump"}, (
        result.reason
    )
    assert time.monotonic() - started < 60
    await _no_backup_left()


# ── WD-3: watchdog during the copy: no snapshot held, B released ──
async def test_wd3_watchdog_during_copy_holds_no_snapshot(world):
    gate = bs.Gate()
    hooks = bs.Hooks()
    hooks.before_copy = gate  # type: ignore[method-assign]
    task = asyncio.ensure_future(
        bs.backup(
            SRC, world["storage"], world["tmp"] / "work", hooks=hooks, watchdog_s=20
        )
    )
    await asyncio.wait_for(gate.reached.wait(), 18)
    conn = await bs.admin()
    try:
        rows = await conn.fetch(
            "SELECT application_name, backend_xmin, backend_xid, state "
            "FROM pg_stat_activity WHERE application_name LIKE 'packly-backup-%'"
        )
    finally:
        await conn.close()
    # Only the coordinator is left, holding B; no transaction, no snapshot.
    assert len(rows) == 1 and not rows[0]["application_name"].startswith(
        "packly-backup-dump-"
    )
    assert rows[0]["backend_xmin"] is None and rows[0]["backend_xid"] is None, dict(
        rows[0]
    )
    assert not await bs.lock_free(SRC, B)
    result = await asyncio.wait_for(task, 60)
    assert (result.status, result.reason) == ("failed", "watchdog_fired_during_copy")
    await _no_backup_left()


# ── WD-4: watchdog during restic: SIGTERM, then SIGKILL; no data snapshot ──
STUBBORN_RESTIC = """#!/bin/sh
# restic for everything except the data backup, which ignores SIGTERM.
case " $* " in
  *" --stdin "*) exec restic "$@" ;;
  *" backup "*)
    trap 'echo TERM >> "{marker}"' TERM
    while :; do sleep 1; done ;;
  *) exec restic "$@" ;;
esac
"""


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
async def test_wd4_watchdog_during_restic_kills_it_and_writes_no_snapshot(world):
    real = await bs.init_restic(world["tmp"])
    marker = world["tmp"] / "restic-term"
    wrapper = world["tmp"] / "stubborn-restic"
    wrapper.write_text(STUBBORN_RESTIC.replace("{marker}", str(marker)))
    wrapper.chmod(0o700)
    restic = Restic(real.processes, binary=str(wrapper), env=real.env)
    started = time.monotonic()
    result = await bs.backup(
        SRC, world["storage"], world["tmp"] / "work", restic=restic, watchdog_s=15
    )
    assert (result.status, result.reason) == ("failed", "watchdog_fired_during_restic")
    assert marker.read_text().count("TERM") >= 1  # SIGTERM first...
    assert not real.processes.running  # ...then SIGKILL: no child left
    assert time.monotonic() - started < 60
    assert await real.snapshots(DATA_TAG) == []
    await _nothing_selectable(real)
    await _no_backup_left()


# ── WD-5: the coordinator is SIGKILLed: B released ──
ROLES_TOML = """expected_settings = []
expected_acls = []
[logical]
packly_test = "owner"
packly_bk_owner = "owner"
[target]
owner = "packly_bk_owner"
login = []
"""


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
async def test_wd5_a_killed_coordinator_releases_b(world):
    roles = world["tmp"] / "roles.toml"
    roles.write_text(ROLES_TOML)
    env = {
        **os.environ,
        "PACKLY_BACKUP_DATABASE_URL": bs.url(SRC),
        "STORAGE_ROOT": str(world["storage"]),
        "PACKLY_BACKUP_ROLES": str(roles),
    }
    blocker = await _block_probe_table()  # the run stalls in pg_dump, B held
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "packly.cli.backup",
        "--work-dir",
        str(world["tmp"] / "work"),
        "--no-restic",
        env=env,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:

        async def b_held() -> bool:
            return not await bs.lock_free(SRC, B)

        await bs.eventually(b_held, timeout=60, what="the backup to take B")
        proc.send_signal(signal.SIGKILL)
        await proc.wait()

        async def coordinator_gone() -> bool:
            conn = await bs.admin()
            try:
                return not await conn.fetchval(
                    "SELECT count(*) FROM pg_stat_activity WHERE application_name "
                    "LIKE 'packly-backup-%' AND application_name NOT LIKE 'packly-backup-dump-%'"
                )
            finally:
                await conn.close()

        await bs.eventually(coordinator_gone, what="the coordinator's session to end")
        for name in (R, B):
            await bs.eventually(
                lambda n=name: bs.lock_free(SRC, n), what=f"{name} released"
            )
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        # The orphaned pg_dump is no longer supervised: end it here.
        await _terminate("packly-backup-dump-%")
        await blocker.close()


# ── WD-6: watchdog after restic, before the attestation ──
async def test_wd6_watchdog_before_the_attestation_is_not_selectable(world):
    restic = await bs.init_restic(world["tmp"])
    gate = bs.Gate()
    hooks = bs.Hooks()
    hooks.after_restic = gate  # type: ignore[method-assign]
    result = await bs.backup(
        SRC,
        world["storage"],
        world["tmp"] / "work",
        hooks=hooks,
        restic=restic,
        watchdog_s=20,
    )
    assert gate.reached.is_set()
    assert (result.status, result.reason) == ("failed", "watchdog_fired_during_restic")
    assert len(await restic.snapshots(DATA_TAG)) == 1  # the data is there...
    await _nothing_selectable(restic)  # ...but never selectable
    await _no_backup_left()


# ── VAC-1 / VAC-2: the snapshot holds back VACUUM only while dumping ──
_NOT_REMOVABLE = re.compile(r"(\d+) are dead but not yet removable")


async def _vacuum_not_removable() -> int:
    conn = await bs.connect(SRC)
    notices: list[str] = []
    conn.add_log_listener(
        lambda _c, m: notices.append(f"{m.message}\n{m.detail or ''}")
    )
    try:
        await conn.execute("VACUUM (VERBOSE) public.bk_probe")
    finally:
        await conn.close()
    counts = [
        int(m.group(1)) for text in notices for m in _NOT_REMOVABLE.finditer(text)
    ]
    assert counts, notices
    return sum(counts)


async def _coordinator_xmin() -> Any:
    conn = await bs.admin()
    try:
        return await conn.fetchval(
            "SELECT backend_xmin FROM pg_stat_activity WHERE application_name LIKE "
            "'packly-backup-%' AND application_name NOT LIKE 'packly-backup-dump-%' "
            "AND application_name NOT LIKE '%-canon'"
        )
    finally:
        await conn.close()


async def test_vac1_vac2_the_snapshot_holds_dead_rows_only_while_dumping(world):
    during, after = bs.Gate(), bs.Gate()
    hooks = bs.Hooks()
    hooks.after_snapshot = during  # type: ignore[method-assign]
    hooks.after_snapshot_closed = after  # type: ignore[method-assign]
    task = asyncio.ensure_future(
        bs.backup(SRC, world["storage"], world["tmp"] / "work", hooks=hooks)
    )
    await asyncio.wait_for(during.reached.wait(), 60)
    assert await _coordinator_xmin() is not None  # VAC-2: xmin while dumping
    conn = await bs.connect(SRC)
    try:
        await conn.execute("DELETE FROM public.bk_probe")  # committed after S
    finally:
        await conn.close()
    assert await _vacuum_not_removable() == 2  # VAC-1: held back by S
    during.release.set()
    await asyncio.wait_for(after.reached.wait(), 60)
    assert await _coordinator_xmin() is None  # VAC-2: gone once T closed
    assert await _vacuum_not_removable() == 0  # VAC-1: removable again
    after.release.set()
    result = await asyncio.wait_for(task, 120)
    assert result.status == "restorable", result
