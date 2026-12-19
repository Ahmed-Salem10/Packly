"""Phase 7.1C: uploads, the orphan sweep and the purge under real commits.

Test matrices (blueprint 7.1C part 1): UP-1..UP-14 (upload failure paths and
cleanup ownership), PC-1..PC-9 (the purge lock protocol B -> P -> F) and
OR-1..OR-6 (the orphan sweep against uploads). Lock state is PROVEN from a
separate observer connection (``pg_try_advisory_lock`` / ``pg_locks``), never
assumed.

Lifecycle: entirely ``e2e_db`` (deselected unless
``PACKLY_RUN_E2E_DB_TESTS=1``). The module runs ``prepare`` once before it
connects to ``packly_e2e`` (destroyed and recreated), uses NullPool engines
with distinct ``application_name`` values, and at teardown checks that no
request, blocker or purge backend is left and that ``packly_test``'s audit
count is unchanged. The storage root is a per-test temporary directory::

    PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/test_files_concurrency.py
"""

import asyncio
import contextlib
import os
import time
import types
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from packly.core import advisory_locks as locks
from packly.core.db import get_db
from packly.core.ratelimit import limiter
from packly.core.storage import LocalFileStorage, object_key, set_storage
from packly.main import app
from packly.modules.files import router as files_router
from packly.modules.files import scanning
from packly.modules.files.lifecycle import ORPHAN_GRACE_S, purge_files
from packly.modules.files.models import Files
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.sessions import SessionService
from tests.identity.auth_helpers import bearer
from tests.test_e2e_lifecycle import E2E_URL, _prepare
from tests.test_members_concurrency import _test_db_audit_count

pytestmark = pytest.mark.e2e_db

REQ, BLOCKER, OBSERVER, PURGE = (
    "packly_files_req",
    "packly_files_blocker",
    "packly_files_observer",
    "packly_files_purge",
)
PNG = b"\x89PNG\r\n\x1a\n" + b"\x01" * 256
OLD = 2 * ORPHAN_GRACE_S


def _engine(name: str, **kwargs) -> AsyncEngine:
    return create_async_engine(
        E2E_URL,
        connect_args={"server_settings": {"application_name": name}},
        **kwargs,
    )


class HookStorage(LocalFileStorage):
    """Local storage with pause and failure points around the rename."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.before_rename: Any = None
        self.after_rename: Any = None
        self.fail_rename: BaseException | None = None
        self.renames: list[tuple[str, str]] = []
        self.after_keys: Any = None

    async def rename(self, source: str, target: str) -> None:
        self.renames.append((source, target))
        if self.before_rename:
            await self.before_rename(source, target)
        if self.fail_rename is not None:
            raise self.fail_rename
        await super().rename(source, target)
        if self.after_rename:
            await self.after_rename(source, target)

    async def keys(self):  # type: ignore[override]
        found = [item async for item in super().keys()]  # noqa: SIM118
        if self.after_keys:
            await self.after_keys(found)
        for item in found:
            yield item


@dataclass
class Hooks:
    before_commit: Any = None
    fail_before_commit: bool = False
    fail_after_commit: bool = False


@dataclass
class Rig:
    req: AsyncEngine
    blocker: AsyncEngine
    observer: AsyncEngine
    purge: AsyncEngine
    client: AsyncClient
    hooks: Hooks = field(default_factory=Hooks)
    org: uuid.UUID = field(default_factory=uuid.uuid4)  # replaced by _setup
    token: str = ""


@pytest.fixture(scope="module")
async def rig():
    prepared = _prepare()
    if prepared.returncode != 0:
        pytest.fail(f"prepare failed (exit {prepared.returncode}): {prepared.stderr}")
    audit_before = await _test_db_audit_count()
    req = _engine(REQ, poolclass=NullPool)
    blocker = _engine(BLOCKER, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    observer = _engine(OBSERVER, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    purge = _engine(PURGE)  # a real pool: the purge must never return a lock to it
    the_rig = Rig(req, blocker, observer, purge, client=None)  # type: ignore[arg-type]

    class HookSession(AsyncSession):
        async def commit(self) -> None:
            hooks = the_rig.hooks
            if hooks.before_commit:
                await hooks.before_commit(self)
            if hooks.fail_before_commit:
                raise RuntimeError("injected: commit failed before reaching the server")
            await super().commit()
            if hooks.fail_after_commit:
                raise RuntimeError("injected: commit result lost")

    async def _per_request_session():
        async with HookSession(req, expire_on_commit=False, autoflush=False) as s:
            yield s

    app.dependency_overrides[get_db] = _per_request_session
    previous_enabled = limiter.enabled
    limiter.enabled = False
    the_rig.client = AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="https://test",
    )
    try:
        async with observer.connect() as conn:
            assert await conn.scalar(sa.text("SELECT current_database()")) == (
                "packly_e2e"
            )
        await _setup(the_rig)
        yield the_rig
    finally:
        await the_rig.client.aclose()
        app.dependency_overrides.clear()
        limiter.enabled = previous_enabled
        await req.dispose()
        await blocker.dispose()
        await purge.dispose()
        async with observer.connect() as conn:
            leftover = await conn.scalar(
                sa.text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = 'packly_e2e'"
                    " AND application_name IN (:a, :b, :c)"
                ),
                {"a": REQ, "b": BLOCKER, "c": PURGE},
            )
        await observer.dispose()
        assert leftover == 0, "request, blocker or purge backends left connected"
        assert await _test_db_audit_count() == audit_before


async def _setup(rig: Rig) -> None:
    async with AsyncSession(rig.req, expire_on_commit=False) as db:
        org = Organizations(name=f"Files {uuid.uuid4().hex[:6]}", type=OrgType.buyer)
        db.add(org)
        await db.flush()
        n = uuid.uuid4().int % 10**8
        user = await UserRepository(db).create_user(
            phone=f"+2012{n:08d}",
            name="Files member",
            email=f"files{uuid.uuid4().hex[:10]}@example.com",
            email_verified_at=datetime.now(UTC),
        )
        db.add(
            Memberships(
                user_id=user.id, organization_id=org.id, role=MembershipType.member
            )
        )
        rig.org = org.id
        await db.commit()
        rig.token = (await SessionService(db).login(user.id)).access_token


@pytest.fixture
def storage(tmp_path, rig):
    backend = HookStorage(tmp_path / "files")
    set_storage(backend)
    rig.hooks = Hooks()
    yield backend
    set_storage(None)
    rig.hooks = Hooks()


class FakeScanner:
    """Reads the whole object (like clamd INSTREAM); optional pause/failure."""

    marks_scanned = False

    def __init__(self, result=None, before=None) -> None:
        self.result = result or scanning.Clean(engine="fake")
        self.before = before

    async def scan(self, chunks):
        if self.before:
            await self.before()
        async for _ in chunks:
            pass
        return self.result


@pytest.fixture
def scanner(monkeypatch):
    fake = FakeScanner()
    monkeypatch.setattr(files_router, "get_scanner", lambda: fake)
    return fake


@pytest.fixture
def fixed_ids(monkeypatch):
    """Choose the upload's (file id, quarantine id) in advance."""
    ids = [uuid.uuid4(), uuid.uuid4()]
    pending = list(ids)
    monkeypatch.setattr(
        files_router,
        "uuid",
        types.SimpleNamespace(uuid4=lambda: pending.pop(0), UUID=uuid.UUID),
    )
    return ids


def _upload(rig: Rig, body: bytes = PNG):
    return rig.client.post(
        f"/v1/organizations/{rig.org}/files",
        content=body,
        headers={
            **bearer(rig.token),
            "Content-Type": "application/octet-stream",
            "X-File-Name": quote("scan.png", safe=""),
        },
    )


def _objects(storage: LocalFileStorage) -> set[str]:
    if not storage.root.exists():
        return set()
    return {
        p.relative_to(storage.root).as_posix()
        for p in storage.root.rglob("*")
        if p.is_file()
    }


def _age(storage: LocalFileStorage, key: str, seconds: float = OLD) -> None:
    path = storage.root / key
    old = time.time() - seconds
    os.utime(path, (old, old))


async def _blob(storage: LocalFileStorage, key: str, body: bytes = PNG) -> None:
    async def one():
        yield body

    await storage.put(key, one(), 1 << 20)


async def _lock_is_free(rig: Rig, name: str) -> bool:
    """Exclusive try from the observer (released at once)."""
    async with rig.observer.connect() as conn:
        got = await conn.scalar(locks.TRY_LOCK, {"k": name})
        if got:
            await conn.execute(locks.UNLOCK, {"k": name})
        return bool(got)


async def _advisory_locks_held(rig: Rig, app_name: str) -> int:
    async with rig.observer.connect() as conn:
        return await conn.scalar(
            sa.text(
                "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a"
                " ON a.pid = l.pid WHERE l.locktype = 'advisory'"
                " AND l.granted AND a.application_name = :app"
            ),
            {"app": app_name},
        )


async def _rows(rig: Rig, file_id: uuid.UUID) -> int:
    async with rig.observer.connect() as conn:
        return await conn.scalar(
            sa.text("SELECT count(*) FROM files WHERE id = :i"), {"i": file_id}
        )


async def _insert_row(rig: Rig, file_id: uuid.UUID, *, status: str = "active"):
    async with AsyncSession(rig.req) as db, db.begin():
        db.add(
            Files(
                id=file_id,
                organization_id=rig.org,
                filename="a.png",
                content_type="image/png",
                size_bytes=len(PNG),
                sha256="0" * 64,
                status=status,
                deleted_at=datetime.now(UTC) if status == "deleted" else None,
            )
        )


class _Ctx:
    def __init__(self, engine: AsyncEngine) -> None:
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)


async def _purge(rig: Rig) -> dict[str, Any]:
    return await purge_files(_Ctx(rig.purge), None)  # type: ignore[arg-type]


async def _assert_purge_left_nothing(rig: Rig) -> None:
    assert rig.purge.pool.checkedout() == 0  # type: ignore[attr-defined]
    assert await _advisory_locks_held(rig, PURGE) == 0
    for name in (locks.BACKUP_FILES, locks.FILES_PURGE):
        assert await _lock_is_free(rig, name)


async def _assert_request_left_nothing(rig: Rig) -> None:
    assert await _advisory_locks_held(rig, REQ) == 0


# ───────────────────────────── UP: uploads ─────────────────────────────
async def test_up0_a_clean_upload_commits_and_releases_f(rig, storage, scanner):
    response = await _upload(rig)
    assert response.status_code == 201, response.text
    file_id = uuid.UUID(response.json()["id"])
    assert _objects(storage) == {object_key(rig.org, file_id)}
    assert await _rows(rig, file_id) == 1
    assert await _lock_is_free(rig, locks.file_object(file_id))
    await _assert_request_left_nothing(rig)


async def test_up1_rename_failure_removes_the_quarantine_and_releases_f(
    rig, storage, scanner, fixed_ids
):
    storage.fail_rename = OSError("injected: disk error")
    response = await _upload(rig)
    assert response.status_code == 500
    assert _objects(storage) == set()
    assert await _rows(rig, fixed_ids[0]) == 0
    assert await _lock_is_free(rig, locks.file_object(fixed_ids[0]))
    await _assert_request_left_nothing(rig)


async def test_up2_infected_file_removes_quarantine_and_never_takes_f(
    rig, storage, scanner, fixed_ids
):
    scanner.result = scanning.Infected(signature="Test-Signature")
    response = await _upload(rig)
    assert response.status_code == 422
    assert response.json()["code"] == "file_rejected_malware"
    assert _objects(storage) == set() and storage.renames == []
    async with rig.observer.connect() as conn:
        audited = await conn.scalar(
            sa.text(
                "SELECT count(*) FROM audit_events WHERE target_id = :i"
                " AND action = 'file.scan_rejected'"
            ),
            {"i": fixed_ids[0]},
        )
    assert audited == 1  # the rejection is committed although the upload fails
    await _assert_request_left_nothing(rig)


async def test_up3_scanner_unavailable_is_503_and_leaves_nothing(rig, storage, scanner):
    scanner.result = scanning.Unavailable("timeout")
    response = await _upload(rig)
    assert response.status_code == 503
    assert response.json()["code"] == "scanner_unavailable"
    assert _objects(storage) == set() and storage.renames == []


async def test_up4_client_disconnect_mid_body_leaves_nothing(rig, storage, scanner):
    async def body():
        yield PNG[:16]
        raise ConnectionResetError("injected: client went away")

    with contextlib.suppress(Exception):
        await rig.client.post(
            f"/v1/organizations/{rig.org}/files",
            content=body(),
            headers={
                **bearer(rig.token),
                "Content-Type": "application/octet-stream",
                "X-File-Name": quote("scan.png", safe=""),
            },
        )
    assert _objects(storage) == set()  # no object and no temporary file
    await _assert_request_left_nothing(rig)


async def test_up5_cancelled_during_scan_removes_the_quarantine(rig, storage, scanner):
    reached, never = asyncio.Event(), asyncio.Event()

    async def pause():
        reached.set()
        await never.wait()

    scanner.before = pause
    task = asyncio.create_task(_upload(rig))
    await asyncio.wait_for(reached.wait(), 10)
    assert len(_objects(storage)) == 1  # the quarantine object exists
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    assert _objects(storage) == set()
    await _assert_request_left_nothing(rig)


async def test_up5b_a_crash_leftover_quarantine_is_swept_once_old(rig, storage):
    leftover = object_key(rig.org, uuid.uuid4())  # a process killed mid-scan
    await _blob(storage, leftover)
    await _purge(rig)
    assert leftover in _objects(storage)  # inside the grace period
    _age(storage, leftover)
    await _purge(rig)
    assert leftover not in _objects(storage)
    await _assert_purge_left_nothing(rig)


async def test_up6_cancelled_right_after_the_rename_removes_both_keys(
    rig, storage, scanner, fixed_ids
):
    reached, never = asyncio.Event(), asyncio.Event()

    async def pause(source, target):
        reached.set()
        await never.wait()

    storage.after_rename = pause
    task = asyncio.create_task(_upload(rig))
    await asyncio.wait_for(reached.wait(), 10)
    assert _objects(storage) == {object_key(rig.org, fixed_ids[0])}
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    assert _objects(storage) == set()
    assert await _rows(rig, fixed_ids[0]) == 0
    assert await _lock_is_free(rig, locks.file_object(fixed_ids[0]))


async def test_up6b_a_foreign_object_at_the_final_key_is_never_removed(
    rig, storage, scanner, fixed_ids
):
    final = object_key(rig.org, fixed_ids[0])
    foreign = b"\x89PNG\r\n\x1a\n" + b"\x02" * 64
    await _blob(storage, final, foreign)
    response = await _upload(rig)
    assert response.status_code >= 500
    assert _objects(storage) == {final}  # the quarantine is gone, not the foreign
    assert (storage.root / final).read_bytes() == foreign


async def test_up7_quota_exceeded_after_the_rename_removes_the_final_object(
    rig, storage, scanner, fixed_ids, monkeypatch
):
    real = files_router._used_bytes
    calls = {"n": 0}

    async def used(db, org_id):
        calls["n"] += 1
        if calls["n"] == 1:  # the early check before the body passes
            return await real(db, org_id)
        return 10**15  # the exact check after the rename refuses

    monkeypatch.setattr(files_router, "_used_bytes", used)
    response = await _upload(rig)
    assert response.json()["code"] == "storage_quota_exceeded", response.text
    assert storage.renames and _objects(storage) == set()
    assert await _rows(rig, fixed_ids[0]) == 0


async def test_up8_a_constraint_error_at_flush_removes_the_final_object(
    rig, storage, scanner, fixed_ids
):
    await _insert_row(rig, fixed_ids[0])  # same primary key: the flush fails
    try:
        response = await _upload(rig)
        assert response.status_code >= 400
        assert storage.renames
        assert _objects(storage) == set()  # no commit attempted: removed
    finally:
        async with rig.observer.connect() as conn:
            await conn.execute(
                sa.text("DELETE FROM files WHERE id = :i"), {"i": fixed_ids[0]}
            )


async def test_up9_commit_result_lost_after_the_server_committed_keeps_the_object(
    rig, storage, scanner, fixed_ids
):
    rig.hooks.fail_after_commit = True
    response = await _upload(rig)
    assert response.status_code == 500
    final = object_key(rig.org, fixed_ids[0])
    assert _objects(storage) == {final}  # never removed after a commit attempt
    assert await _rows(rig, fixed_ids[0]) == 1  # and the row did commit
    _age(storage, final)
    await _purge(rig)
    assert final in _objects(storage)  # its row protects it from the sweep


async def test_up10_failed_commit_keeps_the_object_until_the_sweep(
    rig, storage, scanner, fixed_ids
):
    rig.hooks.fail_before_commit = True
    response = await _upload(rig)
    assert response.status_code == 500
    final = object_key(rig.org, fixed_ids[0])
    assert _objects(storage) == {final}  # outcome "unknown": kept
    assert await _rows(rig, fixed_ids[0]) == 0
    _age(storage, final)
    await _purge(rig)
    assert _objects(storage) == set()  # no row: the locked sweep removes it
    await _assert_purge_left_nothing(rig)


async def test_up11_connection_terminated_between_rename_and_commit(
    rig, storage, scanner, fixed_ids
):
    async def kill(source, target):
        async with rig.observer.connect() as conn:
            killed = await conn.scalar(
                sa.text(
                    "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity"
                    " WHERE datname = 'packly_e2e' AND application_name = :app"
                    " AND state = 'idle in transaction'"
                ),
                {"app": REQ},
            )
        assert killed == 1

    storage.after_rename = kill
    response = await _upload(rig)
    assert response.status_code == 500  # the original error, not the rollback's
    assert _objects(storage) == set()  # cleanup ran although rollback failed
    assert await _rows(rig, fixed_ids[0]) == 0
    assert await _lock_is_free(rig, locks.file_object(fixed_ids[0]))


async def test_up12_f_is_held_from_before_the_rename_until_the_commit(
    rig, storage, scanner, fixed_ids
):
    name = locks.file_object(fixed_ids[0])
    seen: dict[str, bool] = {}

    async def before(source, target):
        seen["before_rename"] = await _lock_is_free(rig, name)

    async def at_commit(session):
        seen["before_commit"] = await _lock_is_free(rig, name)

    storage.before_rename = before
    rig.hooks.before_commit = at_commit
    response = await _upload(rig)
    assert response.status_code == 201
    assert seen == {"before_rename": False, "before_commit": False}
    assert await _lock_is_free(rig, name)  # released by the commit


async def test_up13_the_sweep_skips_an_object_whose_upload_is_paused(
    rig, storage, scanner, fixed_ids
):
    reached, resume = asyncio.Event(), asyncio.Event()
    final = object_key(rig.org, fixed_ids[0])

    async def pause(source, target):
        _age(storage, final)  # looks old: only the F lock protects it
        reached.set()
        await resume.wait()

    storage.after_rename = pause
    task = asyncio.create_task(_upload(rig))
    await asyncio.wait_for(reached.wait(), 10)
    result = await _purge(rig)
    assert final in _objects(storage) and result["skipped"] == 1
    resume.set()
    response = await task
    assert response.status_code == 201
    await _purge(rig)
    assert final in _objects(storage)  # committed row: kept
    await _assert_purge_left_nothing(rig)


async def test_up14_quarantine_removed_mid_scan_is_a_defined_503(
    rig, storage, scanner, fixed_ids
):
    async def remove_quarantine():
        for key in _objects(storage):
            (storage.root / key).unlink()

    scanner.before = remove_quarantine
    response = await _upload(rig)
    assert response.status_code == 503
    assert response.json()["code"] == "upload_interrupted"
    assert _objects(storage) == set() and storage.renames == []
    assert await _rows(rig, fixed_ids[0]) == 0


async def test_up14b_quarantine_removed_before_the_rename_is_a_defined_503(
    rig, storage, scanner, fixed_ids
):
    async def remove(source, target):
        (storage.root / source).unlink()

    storage.before_rename = remove
    response = await _upload(rig)
    assert response.status_code == 503
    assert response.json()["code"] == "upload_interrupted"
    assert _objects(storage) == set()
    assert await _rows(rig, fixed_ids[0]) == 0
    await _assert_request_left_nothing(rig)


# ───────────────────────────── PC: the purge ─────────────────────────────
async def _deleted_file(rig: Rig, storage) -> tuple[uuid.UUID, str]:
    file_id = uuid.uuid4()
    await _insert_row(rig, file_id, status="deleted")
    key = object_key(rig.org, file_id)
    await _blob(storage, key)
    return file_id, key


async def test_pc1_a_second_purge_while_one_runs_does_nothing(rig, storage):
    _, key = await _deleted_file(rig, storage)
    async with rig.blocker.connect() as conn:
        assert await conn.scalar(locks.TRY_LOCK, {"k": locks.FILES_PURGE})
        result = await _purge(rig)
        await conn.execute(locks.UNLOCK, {"k": locks.FILES_PURGE})
    assert result == {"deferred": "purge_running"}
    assert key in _objects(storage)
    await _assert_purge_left_nothing(rig)


async def test_pc2_a_running_backup_defers_the_purge(rig, storage):
    _, key = await _deleted_file(rig, storage)
    async with rig.blocker.connect() as conn:
        await conn.execute(locks.LOCK_EXCLUSIVE, {"k": locks.BACKUP_FILES})
        result = await _purge(rig)
        await conn.execute(locks.UNLOCK, {"k": locks.BACKUP_FILES})
    assert result == {"deferred": "backup_running"}
    assert key in _objects(storage)
    await _purge(rig)
    assert key not in _objects(storage)  # the next run removes it
    await _assert_purge_left_nothing(rig)


async def test_pc3_a_backup_waits_while_a_purge_deletes(rig, storage, monkeypatch):
    _, key = await _deleted_file(rig, storage)
    reached, resume = asyncio.Event(), asyncio.Event()
    real_delete = storage.delete

    async def slow_delete(k):
        reached.set()
        await resume.wait()
        await real_delete(k)

    monkeypatch.setattr(storage, "delete", slow_delete)
    task = asyncio.create_task(_purge(rig))
    await asyncio.wait_for(reached.wait(), 10)
    async with rig.blocker.connect() as conn:
        await conn.execute(sa.text("SET lock_timeout = '200ms'"))
        with pytest.raises(sa.exc.DBAPIError, match="lock timeout"):
            await conn.execute(locks.LOCK_EXCLUSIVE, {"k": locks.BACKUP_FILES})
        resume.set()
        await task
        await conn.execute(locks.LOCK_EXCLUSIVE, {"k": locks.BACKUP_FILES})
        await conn.execute(locks.UNLOCK, {"k": locks.BACKUP_FILES})
    assert key not in _objects(storage)
    await _assert_purge_left_nothing(rig)


async def test_pc4_purge_backend_terminated_mid_run_releases_everything(
    rig, storage, monkeypatch
):
    await _deleted_file(rig, storage)
    real_delete = storage.delete

    async def kill_then_delete(k):
        async with rig.observer.connect() as conn:
            await conn.execute(
                sa.text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                    " WHERE application_name = :app AND datname = 'packly_e2e'"
                ),
                {"app": PURGE},
            )
        await real_delete(k)

    monkeypatch.setattr(storage, "delete", kill_then_delete)
    with pytest.raises(sa.exc.DBAPIError):
        await _purge(rig)
    await _assert_purge_left_nothing(rig)


async def test_pc5_an_exception_mid_run_releases_everything(rig, storage, monkeypatch):
    await _deleted_file(rig, storage)

    async def broken(k):
        raise OSError("injected: storage failure")

    monkeypatch.setattr(storage, "delete", broken)
    with pytest.raises(OSError):
        await _purge(rig)
    await _assert_purge_left_nothing(rig)


async def test_pc6_cancellation_mid_run_releases_everything(rig, storage, monkeypatch):
    await _deleted_file(rig, storage)
    reached, never = asyncio.Event(), asyncio.Event()

    async def pause(k):
        reached.set()
        await never.wait()

    monkeypatch.setattr(storage, "delete", pause)
    task = asyncio.create_task(_purge(rig))
    await asyncio.wait_for(reached.wait(), 10)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    await _assert_purge_left_nothing(rig)


async def test_pc7_an_object_whose_f_is_held_is_skipped_then_removed(rig, storage):
    file_id, key = await _deleted_file(rig, storage)
    async with rig.blocker.connect() as conn:
        assert await conn.scalar(locks.TRY_LOCK, {"k": locks.file_object(file_id)})
        result = await _purge(rig)
        await conn.execute(locks.UNLOCK, {"k": locks.file_object(file_id)})
    assert key in _objects(storage) and result["skipped"] >= 1
    await _purge(rig)
    assert key not in _objects(storage)


async def test_pc8_the_purge_never_returns_a_locked_connection_to_its_pool(
    rig, storage
):
    await _deleted_file(rig, storage)
    for _ in range(3):
        await _purge(rig)
        await _assert_purge_left_nothing(rig)
    # A pooled connection used afterwards holds no advisory lock either.
    async with rig.purge.connect() as conn:
        held = await conn.scalar(
            sa.text(
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'"
                " AND pid = pg_backend_pid()"
            )
        )
    assert held == 0


async def test_pc9_a_deferred_run_removes_no_metadata_rows(rig, storage):
    file_id = uuid.uuid4()
    await _insert_row(rig, file_id, status="deleted")
    async with rig.observer.connect() as conn:
        await conn.execute(
            sa.text(
                "UPDATE files SET deleted_at = now() - interval '31 days' WHERE id = :i"
            ),
            {"i": file_id},
        )
    async with rig.blocker.connect() as conn:
        await conn.execute(locks.LOCK_EXCLUSIVE, {"k": locks.BACKUP_FILES})
        await _purge(rig)
        await conn.execute(locks.UNLOCK, {"k": locks.BACKUP_FILES})
    assert await _rows(rig, file_id) == 1
    result = await _purge(rig)
    assert await _rows(rig, file_id) == 0 and result["rows"] >= 1


# ───────────────────────── OR: the orphan sweep ─────────────────────────
async def test_or1_a_fresh_orphan_is_kept(rig, storage):
    key = object_key(rig.org, uuid.uuid4())
    await _blob(storage, key)
    await _purge(rig)
    assert key in _objects(storage)


async def test_or2_an_old_orphan_is_removed(rig, storage):
    key = object_key(rig.org, uuid.uuid4())
    await _blob(storage, key)
    _age(storage, key)
    result = await _purge(rig)
    assert key not in _objects(storage) and result["orphans"] >= 1


async def test_or3_an_old_object_with_its_row_is_kept(rig, storage):
    file_id = uuid.uuid4()
    await _insert_row(rig, file_id)
    key = object_key(rig.org, file_id)
    await _blob(storage, key)
    _age(storage, key)
    await _purge(rig)
    assert key in _objects(storage)


async def test_or4_an_old_orphan_whose_f_is_held_is_skipped(rig, storage):
    file_id = uuid.uuid4()
    key = object_key(rig.org, file_id)
    await _blob(storage, key)
    _age(storage, key)
    async with rig.blocker.connect() as conn:
        assert await conn.scalar(locks.TRY_LOCK, {"k": locks.file_object(file_id)})
        result = await _purge(rig)
        await conn.execute(locks.UNLOCK, {"k": locks.file_object(file_id)})
    assert key in _objects(storage) and result["skipped"] >= 1
    await _purge(rig)
    assert key not in _objects(storage)


async def test_or5_a_row_committed_after_the_listing_is_seen_under_f(rig, storage):
    file_id = uuid.uuid4()
    key = object_key(rig.org, file_id)
    await _blob(storage, key)
    _age(storage, key)

    async def commit_row(found):
        await _insert_row(rig, file_id)  # the upload commits after the listing

    storage.after_keys = commit_row
    await _purge(rig)
    assert key in _objects(storage)  # re-checked under F: kept


async def test_or6_misplaced_keys_and_old_temporary_files_are_removed(rig, storage):
    file_id = uuid.uuid4()
    await _insert_row(rig, file_id)
    misplaced = object_key(uuid.uuid4(), file_id)  # right id, wrong prefix
    await _blob(storage, misplaced)
    _age(storage, misplaced)
    part = storage.root / rig.org.hex / f".{uuid.uuid4().hex}.{uuid.uuid4().hex}.part"
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_bytes(b"partial")
    os.utime(part, (time.time() - OLD,) * 2)
    await _purge(rig)
    assert misplaced not in _objects(storage) and not part.exists()
    await _assert_purge_left_nothing(rig)
