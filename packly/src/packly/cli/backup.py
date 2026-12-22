"""Phase 7.1C-2: one consistent backup of the database and the file objects.

    python -m packly.cli.backup --work-dir /backup/staging [--no-restic]

Configuration comes from the environment only (never a command-line secret):
``PACKLY_BACKUP_DATABASE_URL`` (libpq URL; the password through
``PGPASSFILE``/``PGPASSWORD``), ``STORAGE_ROOT`` (the file volume, mounted
READ-ONLY), ``RESTIC_REPOSITORY`` + ``RESTIC_PASSWORD_FILE`` (+ storage
credentials), ``PACKLY_BACKUP_ROLES`` (``deploy/backup/roles.toml``).

Sequence (blueprint PR-4), on ONE dedicated, unpooled connection:

1. lock R (try: one run at a time), then lock B exclusive (waits for a
   running purge, bounded by ``lock_timeout``; never deletes happen while B
   is held);
2. snapshot S: the first statement of a REPEATABLE READ READ ONLY
   transaction T is ``pg_export_snapshot()``;
3. ``pg_dump -Fc --snapshot=S --lock-wait-timeout`` runs AT THE SAME TIME as
   the manifest (computed in T, so both describe exactly state S) and the
   file list (read in S);
4. T is closed as soon as pg_dump has exited and the manifest is done, so
   the snapshot never outlives the dump (VAC-2);
5. objects are copied with hash checks, then restic runs, under B only;
6. post-check, then the attestation snapshot: ``restorable``, ``findings``
   or ``failed``.

The watchdog (``--watchdog-seconds``, default 4 h, PROVISIONAL: not
validated against a production-sized database) bounds the whole run. When it
fires: the run is marked failed; pg_dump and restic get SIGTERM, a grace
period, SIGKILL; the dump's server backend is terminated by its
``application_name``; T is rolled back and B released by closing the
connection; a ``failed`` attestation is written if possible. Backstops: run
the process under an external time limit too, and the backup's own sessions
carry statement, idle-in-transaction and idle-session timeouts slightly
ABOVE the watchdog value, plus TCP keepalives.

Exit status: 0 restorable, 2 findings, 1 failed. Output: counts, ids and
reasons only; never row data, never a secret.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import os
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import asyncpg  # type: ignore[import-untyped]

from packly.cli import backup_manifest as bm
from packly.cli.backup_restic import Processes, ProcessFailed, Restic
from packly.cli.backup_roles import RoleConfig, load_roles
from packly.core import advisory_locks

PROVISIONAL_WATCHDOG_S = (
    4 * 3600.0
)  # FD-C6: provisional until staging measures a real run
DEFAULT_LOCK_WAIT_S = 600.0  # pg_dump --lock-wait-timeout and the wait for lock B
BACKSTOP_MARGIN_S = 300.0  # server-side session limits sit this far above the watchdog
CHUNK = 1024 * 1024

_KEY_SQL = "hashtextextended($1, 0)"


class BackupFailed(RuntimeError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class Hooks:
    """Test hook points (deterministic concurrency tests; no sleeps)."""

    async def after_lock(self) -> None: ...
    async def after_snapshot(self, snapshot: str) -> None: ...
    async def after_snapshot_closed(self) -> None: ...
    async def before_copy(self, key: str) -> None: ...
    async def before_restic(self) -> None: ...
    async def after_restic(self) -> None: ...


@dataclass
class BackupConfig:
    database_url: str
    storage_root: Path
    work_dir: Path
    roles: RoleConfig
    restic: Restic | None = None
    watchdog_s: float = PROVISIONAL_WATCHDOG_S
    lock_wait_s: float = DEFAULT_LOCK_WAIT_S
    backup_lock_timeout_s: float = DEFAULT_LOCK_WAIT_S
    grace_s: float = 10.0
    pg_dump: str = "pg_dump"
    pg_restore: str = "pg_restore"
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def app_name(self) -> str:
        return f"packly-backup-{self.run_id[:12]}"

    @property
    def dump_app_name(self) -> str:
        return f"packly-backup-dump-{self.run_id[:12]}"


@dataclass
class BackupResult:
    status: str  # restorable | findings | failed
    run_id: str
    reason: str | None = None
    findings: list[str] = field(default_factory=list)
    manifest_sha256: str | None = None
    data_snapshot: str | None = None
    attestation_snapshot: str | None = None
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        return {"restorable": 0, "findings": 2}.get(self.status, 1)


@dataclass
class _Run:
    cfg: BackupConfig
    processes: Processes
    conn: asyncpg.Connection | None = None
    transaction: Any = None
    stage: str = "start"


def _server_settings(cfg: BackupConfig) -> dict[str, str]:
    backstop_ms = str(int((cfg.watchdog_s + BACKSTOP_MARGIN_S) * 1000))
    return {
        **bm.SESSION_SETTINGS,
        "application_name": cfg.app_name,
        "statement_timeout": backstop_ms,
        "idle_in_transaction_session_timeout": backstop_ms,
        "idle_session_timeout": backstop_ms,
        "lock_timeout": str(int(cfg.lock_wait_s * 1000)),
        "tcp_keepalives_idle": "60",
        "tcp_keepalives_interval": "10",
        "tcp_keepalives_count": "6",
        "client_connection_check_interval": "5s",
    }


def _private_dir(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        path.chmod(0o700)


def _prepare_work_dir(work_dir: Path) -> None:
    if work_dir.exists() and any(work_dir.iterdir()):
        raise BackupFailed("work_dir_not_empty")
    _private_dir(work_dir)
    _private_dir(work_dir / "files")


# How a lost session surfaces. When the server ends an idle session, asyncpg
# reads its FATAL message before it sees the socket close; a query issued in
# between raises InternalClientError, which is neither a PostgresError nor an
# InterfaceError. It must be a reported failure (with a failed attestation)
# like the others, never an exception that escapes run_backup.
_CONNECTION_ERRORS = (
    asyncpg.PostgresError,
    asyncpg.InterfaceError,
    asyncpg.InternalClientError,
    OSError,
)


async def run_backup(cfg: BackupConfig, hooks: Hooks | None = None) -> BackupResult:
    hooks = hooks or Hooks()
    # ONE registry for every child, restic's included: the watchdog's
    # stop_all() must reach a running restic too (WD-4).
    processes = cfg.restic.processes if cfg.restic is not None else Processes()
    processes.grace_s = cfg.grace_s
    run = _Run(cfg, processes)
    result = BackupResult(status="failed", run_id=cfg.run_id)
    task = asyncio.ensure_future(_backup(run, hooks, result))
    try:
        await asyncio.wait_for(asyncio.shield(task), cfg.watchdog_s)
    except TimeoutError:
        result.status, result.reason = "failed", f"watchdog_fired_during_{run.stage}"
        task.cancel()
        with contextlib.suppress(BaseException):
            await task
    except BackupFailed as error:
        result.status, result.reason = "failed", error.reason
    except ProcessFailed as error:
        result.status, result.reason = (
            "failed",
            f"{error.what.replace(' ', '_')}_failed",
        )
    except _CONNECTION_ERRORS as error:
        result.status, result.reason = (
            "failed",
            f"{type(error).__name__}_during_{run.stage}",
        )
    finally:
        await _release(run)
    if (
        result.status == "failed"
        and cfg.restic is not None
        and result.attestation_snapshot is None
    ):
        # "Write a failed attestation if possible": a record that this run
        # exists and must never be selected.
        with contextlib.suppress(Exception):
            result.attestation_snapshot = await asyncio.wait_for(
                cfg.restic.backup_attestation(_attestation(cfg, result)), 120
            )
    return result


async def _release(run: _Run) -> None:
    """Stop children, end the dump's backend, roll back T and release B."""
    await run.processes.stop_all()
    if run.stage in {"dump", "snapshot"}:
        await _terminate_dump_backend(run.cfg)
    if run.conn is not None and not run.conn.is_closed():
        try:
            # Closing the session rolls back T and releases R and B.
            await asyncio.wait_for(run.conn.close(), 10)
        except (TimeoutError, *_CONNECTION_ERRORS):
            run.conn.terminate()
    run.conn = None


async def _terminate_dump_backend(cfg: BackupConfig) -> None:
    """pg_dump's backend may still wait on a lock after the client died."""
    with contextlib.suppress(Exception):
        conn = await asyncio.wait_for(
            asyncpg.connect(
                cfg.database_url, server_settings={"application_name": cfg.app_name}
            ),
            10,
        )
        try:
            await conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE application_name = $1 AND pid <> pg_backend_pid()",
                cfg.dump_app_name,
            )
        finally:
            await conn.close()


async def _manifest(cfg: BackupConfig, conn: asyncpg.Connection) -> dict[str, Any]:
    """The database manifest in the snapshot, with a second connection
    (same settings, temporary objects only, always rolled back) that puts
    check constraints and expression indexes in canonical form."""
    canon_conn = await asyncpg.connect(
        cfg.database_url,
        server_settings={
            **_server_settings(cfg),
            "application_name": f"{cfg.app_name}-canon",
        },
    )
    try:
        async with bm.Canonicalizer(canon_conn) as canon:
            return await bm.database_manifest(conn, cfg.roles.map, canon)
    finally:
        await canon_conn.close()


async def _backup(run: _Run, hooks: Hooks, result: BackupResult) -> None:
    cfg = run.cfg
    _prepare_work_dir(cfg.work_dir)
    run.stage = "connect"
    run.conn = conn = await asyncpg.connect(
        cfg.database_url, server_settings=_server_settings(cfg)
    )

    run.stage = "lock"
    if not await conn.fetchval(
        f"SELECT pg_try_advisory_lock({_KEY_SQL})", advisory_locks.BACKUP_RUN
    ):
        raise BackupFailed("backup_already_running")
    await conn.execute(f"SET lock_timeout = {int(cfg.backup_lock_timeout_s * 1000)}")
    try:
        await conn.fetchval(
            f"SELECT pg_advisory_lock({_KEY_SQL})", advisory_locks.BACKUP_FILES
        )
    except asyncpg.LockNotAvailableError as error:
        raise BackupFailed("backup_lock_timeout") from error
    await conn.execute(f"SET lock_timeout = {int(cfg.lock_wait_s * 1000)}")
    await hooks.after_lock()

    run.stage = "snapshot"
    run.transaction = conn.transaction(isolation="repeatable_read", readonly=True)
    await run.transaction.start()
    snapshot = await conn.fetchval("SELECT pg_export_snapshot()")
    await hooks.after_snapshot(snapshot)

    run.stage = "dump"
    dump_path = cfg.work_dir / "db.dump"
    env = {**os.environ, "PGAPPNAME": cfg.dump_app_name}
    dump = await run.processes.start(
        [
            cfg.pg_dump,
            "--format=custom",
            f"--snapshot={snapshot}",
            f"--lock-wait-timeout={int(cfg.lock_wait_s * 1000)}ms",
            "--no-password",
            f"--file={dump_path}",
            f"--dbname={cfg.database_url}",
        ],
        env=env,
        stdout_file=cfg.work_dir / "pg_dump.out",
        stderr_file=cfg.work_dir / "pg_dump.err",
    )
    database = await _manifest(cfg, conn)
    files = [
        {
            "id": str(r["id"]),
            "key": f"{r['organization_id'].hex}/{r['id'].hex}",
            "size": int(r["size_bytes"]),
            "sha256": r["sha256"],
        }
        for r in await conn.fetch(
            "SELECT id, organization_id, size_bytes, sha256 FROM public.files "
            "WHERE status = 'active' ORDER BY id"
        )
    ]
    code, _, _ = await run.processes.wait(dump)
    if code != 0:
        raise BackupFailed("pg_dump_failed")
    await run.transaction.commit()  # close T: the snapshot ends with the dump
    run.transaction = None
    run.stage = "copy"
    await hooks.after_snapshot_closed()

    findings: list[str] = []
    findings += [f"invalid_index:{name}" for name in database["invalid_indexes"]]
    if database["settings"] != cfg.roles.expected_settings:
        findings.append("unexpected_settings")
    if database["acls"] != cfg.roles.expected_acls:
        findings.append("unexpected_acl")

    copied = 0
    for entry in files:
        await hooks.before_copy(entry["key"])
        problem = await asyncio.to_thread(_copy_object, cfg, entry)
        if problem:
            findings.append(f"{problem}:{entry['id']}")
        else:
            copied += 1
        if copied % 100 == 0:
            await conn.fetchval("SELECT 1")  # fail early if the session (and B) is gone
    # The session that holds B must still be the same one: a terminated
    # connection is never reopened, so success here proves B was held
    # throughout the copy (BT-7, ST-4).
    await conn.fetchval("SELECT 1")

    run.stage = "post_check"
    dump_sha = await asyncio.to_thread(_sha256_file, dump_path)
    await run.processes.run(
        "pg_restore --list",
        [cfg.pg_restore, "--list", str(dump_path)],
        stdout_file=cfg.work_dir / "pg_restore.list",
    )
    manifest = {
        "format": bm.MANIFEST_FORMAT,
        "run_id": cfg.run_id,
        "created_at": datetime.now(UTC).isoformat(),
        "database": database,
        "files": files,
        "dump": {
            "file": "db.dump",
            "sha256": dump_sha,
            "bytes": dump_path.stat().st_size,
        },
        "findings": sorted(findings),
    }
    payload = bm.canonical(manifest)
    (cfg.work_dir / "manifest.json").write_bytes(payload)
    for leftover in ("pg_dump.out", "pg_dump.err", "pg_restore.list"):
        (cfg.work_dir / leftover).unlink(missing_ok=True)
    result.manifest_sha256 = hashlib.sha256(payload).hexdigest()
    result.findings = sorted(findings)
    result.counts = {
        "tables": len(database["tables"]),
        "files": len(files),
        "files_copied": copied,
        "findings": len(findings),
    }

    run.stage = "restic"
    status = "findings" if findings else "restorable"
    if cfg.restic is not None:
        await hooks.before_restic()
        result.data_snapshot = await cfg.restic.backup_dir(cfg.work_dir, cfg.run_id)
        await hooks.after_restic()
        # Post-check: the manifest in the repository is the one just written.
        stored = await cfg.restic.dump(
            result.data_snapshot, f"{cfg.work_dir.resolve().as_posix()}/manifest.json"
        )
        if hashlib.sha256(stored).hexdigest() != result.manifest_sha256:
            raise BackupFailed("stored_manifest_mismatch")
        run.stage = "attestation"
        result.status = status
        result.attestation_snapshot = await cfg.restic.backup_attestation(
            _attestation(cfg, result)
        )
    result.status = status
    run.stage = "done"


def _copy_object(cfg: BackupConfig, entry: dict[str, Any]) -> str | None:
    source = cfg.storage_root / entry["key"]
    target = cfg.work_dir / "files" / entry["key"]
    _private_dir(target.parent)
    digest, size = hashlib.sha256(), 0
    try:
        with open(source, "rb") as src, open(target, "xb") as dst:
            os.chmod(target, 0o600)
            while chunk := src.read(CHUNK):
                digest.update(chunk)
                size += len(chunk)
                dst.write(chunk)
    except FileNotFoundError:
        target.unlink(missing_ok=True)
        return "object_missing"
    if size != entry["size"] or digest.hexdigest() != entry["sha256"]:
        target.unlink(missing_ok=True)
        return "object_mismatch"
    return None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _attestation(cfg: BackupConfig, result: BackupResult) -> dict[str, Any]:
    return {
        "format": 1,
        "run_id": cfg.run_id,
        "status": result.status,
        "reason": result.reason,
        "data_snapshot": result.data_snapshot if result.status != "failed" else None,
        "manifest_sha256": result.manifest_sha256,
        "staging_path": cfg.work_dir.resolve().as_posix(),
        "findings": result.findings,
        "created_at": datetime.now(UTC).isoformat(),
    }


def _report(result: BackupResult) -> str:
    return json.dumps(
        {
            "event": "backup_finished",
            "status": result.status,
            "run_id": result.run_id,
            "reason": result.reason,
            "findings": result.findings,
            "counts": result.counts,
            "data_snapshot": result.data_snapshot,
            "attestation_snapshot": result.attestation_snapshot,
        },
        sort_keys=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="packly.cli.backup")
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--no-restic", action="store_true", help="local rehearsal only")
    parser.add_argument(
        "--watchdog-seconds", type=float, default=PROVISIONAL_WATCHDOG_S
    )
    parser.add_argument("--lock-wait-seconds", type=float, default=DEFAULT_LOCK_WAIT_S)
    args = parser.parse_args(argv)
    try:
        url = os.environ["PACKLY_BACKUP_DATABASE_URL"]
        storage = Path(os.environ["STORAGE_ROOT"])
        roles = load_roles(Path(os.environ["PACKLY_BACKUP_ROLES"]))
    except KeyError as missing:
        print(json.dumps({"event": "backup_refused", "missing": str(missing)}))
        return 1
    processes = Processes()
    cfg = BackupConfig(
        database_url=url,
        storage_root=storage,
        work_dir=args.work_dir,
        roles=roles,
        restic=None if args.no_restic else Restic(processes),
        watchdog_s=args.watchdog_seconds,
        lock_wait_s=args.lock_wait_seconds,
        backup_lock_timeout_s=args.lock_wait_seconds,
    )
    result = asyncio.run(run_backup(cfg))
    print(_report(result))
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
