"""Shared harness for the Phase 7.1C-2 backup and restore tests (``backup`` marker).

Runs inside the rehearsal container (``tests/backup_rehearsal/run.sh``):
PostgreSQL 16 on 127.0.0.1 with pg_dump/pg_restore/psql 16 and restic on
PATH. Every database here is a throwaway ``packly_bk_*_test`` created from
the migrated ``packly_test`` template and dropped afterwards; the names are
checked against the test guard's rules before any statement runs.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import asyncpg  # type: ignore[import-untyped]

from packly.cli.backup import BackupConfig, BackupResult, Hooks, run_backup
from packly.cli.backup_restic import Processes, Restic
from packly.cli.backup_roles import RoleConfig, parse_roles
from packly.cli.restore import RestoreConfig, RestoreResult, run_restore
from tests import GUARD
from tests._safety import _LOCAL

DB = GUARD.db
# The guard normalises every local host name to one sentinel.
assert DB.host == _LOCAL, "backup tests use a local server only"
USER, PASSWORD, PORT = "packly_test", "packly_test_only", DB.port
REPO_ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP_SQL = REPO_ROOT / "deploy" / "backup" / "bootstrap_roles.sql"

ROLES: RoleConfig = parse_roles(
    {
        "logical": {"packly_test": "owner", "packly_bk_owner": "owner"},
        "target": {"owner": "packly_bk_owner", "login": []},
    }
)


def url(database: str) -> str:
    assert (
        database == "postgres"
        or (database.startswith("packly_bk_") and database.endswith("_test"))
        or "__restoring_" in database
    ), database
    return f"postgresql://{USER}:{PASSWORD}@127.0.0.1:{PORT}/{database}"


ADMIN_URL = url("postgres")


async def admin() -> asyncpg.Connection:
    return await asyncpg.connect(ADMIN_URL)


async def connect(database: str, **settings: str) -> asyncpg.Connection:
    return await asyncpg.connect(url(database), server_settings=settings or None)


async def drop_database(name: str) -> None:
    conn = await admin()
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    finally:
        await conn.close()


async def create_source(name: str) -> None:
    await drop_database(name)
    conn = await admin()
    try:
        await conn.execute(f'CREATE DATABASE "{name}" TEMPLATE packly_test')
    finally:
        await conn.close()


PROBE_DDL = """
CREATE TABLE public.bk_probe (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    t text NOT NULL,
    f double precision NOT NULL,
    v vector(3) NOT NULL,
    j jsonb NOT NULL
)
"""


@dataclass
class Seed:
    org: uuid.UUID
    user: uuid.UUID
    files: list[dict[str, Any]] = field(default_factory=list)


async def seed(database: str, storage: Path, *, files: int = 3) -> Seed:
    """A user, an organization, active files with their objects, a live
    session, a queued email message with its pending job, and probe rows."""
    data = Seed(org=uuid.uuid4(), user=uuid.uuid4())
    conn = await connect(database)
    try:
        await conn.execute(PROBE_DDL)
        await conn.execute(
            "INSERT INTO public.bk_probe (t, f, v, j) VALUES "
            "('alpha', 0.1, '[1,2,3]', '{\"a\": 1}'), "
            "('beta', 1e-300, '[0.5,0.25,0.125]', '{\"b\": [1, 2]}')"
        )
        await conn.execute(
            "INSERT INTO public.users (id, name, email) VALUES ($1, 'Backup', $2)",
            data.user,
            f"bk-{data.user.hex[:8]}@example.com",
        )
        await conn.execute(
            "INSERT INTO public.organizations (id, name, type) VALUES ($1, 'Backup org', 'buyer')",
            data.org,
        )
        await conn.execute(
            "INSERT INTO public.sessions (id, user_id, expires_at) "
            "VALUES ($1, $2, now() + interval '1 day')",
            uuid.uuid4(),
            data.user,
        )
        message = uuid.uuid4()
        await conn.execute(
            "INSERT INTO public.email_messages (id, kind) VALUES ($1, 'test.notice')",
            message,
        )
        await conn.execute(
            "INSERT INTO public.jobs (id, kind, queue, status, payload, max_attempts, dedupe_key) "
            "VALUES ($1, 'email.send', 'email', 'queued', $2::jsonb, 5, $3)",
            uuid.uuid4(),
            json.dumps({"message_id": str(message)}),
            f"email:{message}",
        )
        for _ in range(files):
            data.files.append(await add_file(conn, storage, data.org))
    finally:
        await conn.close()
    return data


async def add_file(
    conn: asyncpg.Connection, storage: Path, org: uuid.UUID, body: bytes | None = None
) -> dict[str, Any]:
    file_id = uuid.uuid4()
    body = body if body is not None else os.urandom(4096)
    key = f"{org.hex}/{file_id.hex}"
    path = storage / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    await conn.execute(
        "INSERT INTO public.files (id, organization_id, filename, content_type, size_bytes, sha256) "
        "VALUES ($1, $2, 'f.bin', 'application/octet-stream', $3, $4)",
        file_id,
        org,
        len(body),
        digest,
    )
    return {"id": str(file_id), "key": key, "size": len(body), "sha256": digest}


def restic_env(tmp: Path) -> dict[str, str]:
    repo, password = tmp / "restic-repo", tmp / "restic-password"
    if not password.exists():
        password.write_text("rehearsal-only-not-a-secret\n")
        password.chmod(0o600)
    return {
        **os.environ,
        "RESTIC_REPOSITORY": str(repo),
        "RESTIC_PASSWORD_FILE": str(password),
    }


async def init_restic(tmp: Path) -> Restic:
    env = restic_env(tmp)
    processes = Processes(grace_s=2)
    if not (tmp / "restic-repo").exists():
        await processes.run("restic init", ["restic", "--quiet", "init"], env=env)
    return Restic(processes, env=env)


def backup_config(
    database: str,
    storage: Path,
    work: Path,
    *,
    restic: Restic | None = None,
    **overrides: Any,
) -> BackupConfig:
    return BackupConfig(
        database_url=url(database),
        storage_root=storage,
        work_dir=work,
        roles=ROLES,
        restic=restic,
        grace_s=2,
        **overrides,
    )


async def backup(
    database: str, storage: Path, work: Path, *, hooks: Hooks | None = None, **kw: Any
) -> BackupResult:
    return await run_backup(backup_config(database, storage, work, **kw), hooks)


async def restore(target: str, files: Path, **kw: Any) -> RestoreResult:
    cfg = RestoreConfig(
        admin_url=ADMIN_URL,
        database=target,
        files_target=files,
        roles=ROLES,
        bootstrap_sql=BOOTSTRAP_SQL,
        processes=Processes(grace_s=2),
        **kw,
    )
    return await run_restore(cfg)


def manifest(work: Path) -> dict[str, Any]:
    return json.loads((work / "manifest.json").read_bytes())


def write_manifest(work: Path, document: dict[str, Any]) -> None:
    (work / "manifest.json").write_text(json.dumps(document, sort_keys=True))


class Gate:
    """A hook point that pauses the backup until the test releases it."""

    def __init__(self) -> None:
        self.reached = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(self, *_: Any) -> None:
        self.reached.set()
        await self.release.wait()


ADVISORY_KEY_SQL = "hashtextextended($1, 0)"


async def lock_free(database: str, name: str) -> bool:
    """The advisory lock ``name`` can be taken exclusive (try) by a fresh
    session, so nobody holds it; released again at once."""
    conn = await connect(database)
    try:
        return bool(
            await conn.fetchval(
                f"SELECT pg_try_advisory_lock({ADVISORY_KEY_SQL})", name
            )
        )
    finally:
        await conn.close()


async def eventually(check: Any, timeout: float = 15, what: str = "condition") -> None:
    """Poll an async predicate: a closed session's locks are released by the
    server shortly after the client returns, not at the same instant."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not await check():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        await asyncio.sleep(0.2)
