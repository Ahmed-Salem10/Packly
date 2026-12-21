"""Production role model: init -> migrate -> backup -> restore -> verify.

``backup`` marker (opt-in, rehearsal container: tests/backup_rehearsal/run.sh).

Proves the ownership model of deploy/selfhosted/ end to end, with the REAL
deployment files: the production init script
(deploy/selfhosted/initdb/10-packly.sh), deploy/backup/roles.toml and
deploy/backup/bootstrap_roles.sql. The other backup tests use their own
role map and a superuser owner, so they cannot catch an ownership mismatch.

The model being proven:

* source: the LOGIN, non-superuser role ``packly`` owns the database and,
  because Alembic runs as it without SET ROLE, every object the migrations
  create. The public schema stays owned by ``pg_database_owner``;
* restored: ``packly_owner`` (NOLOGIN) owns the database and every restored
  object (``pg_restore --no-owner --role=packly_owner``); ``packly`` is a
  member WITH INHERIT, so the application and later migrations work without
  SET ROLE;
* both names map to the logical ``owner``, so the manifest of the source and
  of the restored database are equal and ``verify_restore`` passes.

A negative control keeps the demo's former ``ALTER SCHEMA public OWNER`` and
shows that every restore would then fail verification.

The rehearsal cluster stands in for the production server: the superuser
``packly_test`` plays the image's ``postgres`` superuser (init script and
restore administrator).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import uuid
from pathlib import Path

import asyncpg  # type: ignore[import-untyped]
import pytest

from packly.cli import verify_restore
from packly.cli.backup import BackupConfig, run_backup
from packly.cli.backup_restic import Processes
from packly.cli.backup_roles import RoleConfig, load_roles
from packly.cli.restore import RestoreConfig, run_restore
from tests import backup_support as bs

pytestmark = pytest.mark.backup

INIT_SCRIPT = bs.REPO_ROOT / "deploy" / "selfhosted" / "initdb" / "10-packly.sh"
ROLES_TOML = bs.REPO_ROOT / "deploy" / "backup" / "roles.toml"
PROJECT = bs.REPO_ROOT / "packly"

SRC = "packly_bk_prodinit_src_test"
DST = "packly_bk_prodinit_dst_test"
APP_ROLE = "packly"
OWNER_ROLE = "packly_owner"
APP_PASSWORD = "rehearsal-only-not-a-secret"

# A role name the manifest could not map ("?name") must never appear.
UNMAPPED = re.compile(r'"\?[A-Za-z_]')


def roles() -> RoleConfig:
    return load_roles(ROLES_TOML)


def app_url(database: str, *, driver: str = "postgresql") -> str:
    assert (
        database.startswith("packly_bk_prodinit_") and database.endswith("_test")
    ) or "__restoring_" in database, database
    return f"{driver}://{APP_ROLE}:{APP_PASSWORD}@127.0.0.1:{bs.PORT}/{database}"


async def _cleanup() -> None:
    conn = await bs.admin()
    try:
        names = await conn.fetch(
            "SELECT datname FROM pg_database WHERE datname LIKE 'packly\\_bk\\_prodinit\\_%'"
        )
        for row in names:
            await conn.execute(
                f'DROP DATABASE IF EXISTS "{row["datname"]}" WITH (FORCE)'
            )
        for role in (APP_ROLE, OWNER_ROLE):
            await conn.execute(f'DROP ROLE IF EXISTS "{role}"')
    finally:
        await conn.close()


@pytest.fixture
async def clean_cluster():
    await _cleanup()
    yield
    await _cleanup()


async def _run(argv: list[str], env: dict[str, str], cwd: Path | None = None) -> str:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        env=env,
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await proc.communicate()
    text = out.decode("utf-8", "replace")
    assert proc.returncode == 0, f"{argv[:3]} exited {proc.returncode}:\n{text}"
    return text


async def _production_init(database: str) -> None:
    """What the postgres image's entrypoint does on an empty volume: create
    POSTGRES_DB, then run docker-entrypoint-initdb.d as POSTGRES_USER."""
    conn = await bs.admin()
    try:
        await conn.execute(f'CREATE DATABASE "{database}"')
    finally:
        await conn.close()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": "/tmp",
        "POSTGRES_USER": bs.USER,
        "POSTGRES_DB": database,
        "PACKLY_DB_APP_PASSWORD": APP_PASSWORD,
        "PGHOST": "127.0.0.1",
        "PGPORT": str(bs.PORT),
        "PGPASSWORD": bs.PASSWORD,
    }
    await _run(["sh", str(INIT_SCRIPT)], env)


async def _alembic(database: str, *args: str) -> str:
    """``alembic <args>`` as the application role, exactly as production runs
    ``alembic upgrade head`` (no SET ROLE, no superuser)."""
    env = {
        **os.environ,
        "APP_ENV": "test",
        "DATABASE_URL": app_url(database, driver="postgresql+asyncpg"),
    }
    return await _run([sys.executable, "-m", "alembic", *args], env, cwd=PROJECT)


async def _owners(database: str) -> dict[str, set[str]]:
    """Owners of the database, the public schema and every non-extension
    user object (relations incl. sequences and indexes, functions, types)."""
    conn = await bs.connect(database)
    user_ns = (
        "n.nspname NOT IN ('pg_catalog', 'information_schema') "
        "AND n.nspname NOT LIKE 'pg\\_toast%' AND n.nspname NOT LIKE 'pg\\_temp%'"
    )

    def not_ext(catalog: str, oid: str) -> str:
        return (
            "NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = "
            f"'{catalog}'::regclass AND d.objid = {oid} AND d.deptype = 'e')"
        )

    try:
        return {
            "database": {
                await conn.fetchval(
                    "SELECT pg_get_userbyid(datdba) FROM pg_database "
                    "WHERE datname = current_database()"
                )
            },
            "public_schema": {
                await conn.fetchval(
                    "SELECT pg_get_userbyid(nspowner) FROM pg_namespace "
                    "WHERE nspname = 'public'"
                )
            },
            "relations": {
                r[0]
                for r in await conn.fetch(
                    "SELECT DISTINCT pg_get_userbyid(c.relowner) FROM pg_class c "
                    f"JOIN pg_namespace n ON n.oid = c.relnamespace WHERE {user_ns} "
                    f"AND {not_ext('pg_class', 'c.oid')}"
                )
            },
            "functions": {
                r[0]
                for r in await conn.fetch(
                    "SELECT DISTINCT pg_get_userbyid(p.proowner) FROM pg_proc p "
                    f"JOIN pg_namespace n ON n.oid = p.pronamespace WHERE {user_ns} "
                    f"AND {not_ext('pg_proc', 'p.oid')}"
                )
            },
            # The implicit array type of an extension's base type (vector's
            # _vector, ...) is not itself an extension member: it belongs to
            # whoever created the extension (the superuser) on the source AND
            # on the restore (the restore creates the extensions as the
            # administrator). The manifest never fingerprints it (types:
            # domain, enum, range, multirange only). Excluded here because its
            # element type is an extension member, never because of its owner.
            "types": {
                r[0]
                for r in await conn.fetch(
                    "SELECT DISTINCT pg_get_userbyid(t.typowner) FROM pg_type t "
                    f"JOIN pg_namespace n ON n.oid = t.typnamespace WHERE {user_ns} "
                    f"AND {not_ext('pg_type', 't.oid')} "
                    f"AND NOT (t.typelem <> 0 AND {not_ext('pg_type', 't.typelem')} IS FALSE)"
                )
            },
            "extension_array_types": {
                f"{r[0]}:{r[1]}"
                for r in await conn.fetch(
                    "SELECT t.typname, pg_get_userbyid(t.typowner) FROM pg_type t "
                    f"JOIN pg_namespace n ON n.oid = t.typnamespace WHERE {user_ns} "
                    f"AND t.typelem <> 0 AND {not_ext('pg_type', 't.typelem')} IS FALSE"
                )
            },
        }
    finally:
        await conn.close()


async def _seed_as_application(database: str, storage: Path) -> None:
    """Data written through the application role, so every object (also the
    probe table) is owned the way production owns it."""
    conn = await asyncpg.connect(app_url(database))
    try:
        await conn.execute(bs.PROBE_DDL)
        await conn.execute(
            "INSERT INTO public.bk_probe (t, f, v, j) VALUES "
            "('alpha', 0.1, '[1,2,3]', '{\"a\": 1}')"
        )
        user, org = uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO public.users (id, name, email) VALUES ($1, 'Prod roles', $2)",
            user,
            f"pr-{user.hex[:8]}@example.com",
        )
        await conn.execute(
            "INSERT INTO public.organizations (id, name, type) VALUES ($1, 'Prod org', 'buyer')",
            org,
        )
        await conn.execute(
            "INSERT INTO public.sessions (id, user_id, expires_at) "
            "VALUES ($1, $2, now() + interval '1 day')",
            uuid.uuid4(),
            user,
        )
        for _ in range(2):
            await bs.add_file(conn, storage, org)
    finally:
        await conn.close()


async def _prepare_source(tmp: Path, *, alter_public_schema: bool = False) -> Path:
    storage = tmp / "files"
    storage.mkdir()
    await _production_init(SRC)
    if alter_public_schema:
        # The demo init's former line, kept here only as the negative control.
        conn = await bs.connect(SRC)
        try:
            await conn.execute(f'ALTER SCHEMA public OWNER TO "{APP_ROLE}"')
        finally:
            await conn.close()
    await _alembic(SRC, "upgrade", "head")
    await _seed_as_application(SRC, storage)
    return storage


async def _backup(database: str, storage: Path, work: Path, tmp: Path):
    cfg = BackupConfig(
        database_url=app_url(database),
        storage_root=storage,
        work_dir=work,
        roles=roles(),
        restic=await bs.init_restic(tmp),
        grace_s=2,
    )
    return await run_backup(cfg)


async def _restore(target: str, files: Path, tmp: Path):
    cfg = RestoreConfig(
        admin_url=bs.ADMIN_URL,
        database=target,
        files_target=files,
        roles=roles(),
        restic=await bs.init_restic(tmp),
        bootstrap_sql=bs.BOOTSTRAP_SQL,
        processes=Processes(grace_s=2),
    )
    return await run_restore(cfg)


def _assert_all_roles_mapped(document: dict) -> None:
    database = document["database"]
    for part in ("fingerprint", "acls", "settings"):
        text = json.dumps(database[part])
        assert not UNMAPPED.search(text), (part, UNMAPPED.findall(text))


async def test_roles_toml_names_the_production_login_role():
    config = roles()
    assert config.map(APP_ROLE) == "owner"
    assert config.map(OWNER_ROLE) == "owner"
    assert config.owner == OWNER_ROLE and config.login == (APP_ROLE,)


async def test_production_init_migrate_backup_restore_verify(clean_cluster, tmp_path):
    storage = await _prepare_source(tmp_path)

    # Source ownership: the login role owns the database and every object
    # Alembic created; the public schema is untouched.
    src = await _owners(SRC)
    assert src["database"] == {APP_ROLE}
    assert src["public_schema"] == {"pg_database_owner"}
    assert src["relations"] == {APP_ROLE}
    assert src["functions"] <= {APP_ROLE}
    assert src["types"] == {APP_ROLE}, src
    # Only extension array types (_vector, ...) belong to the superuser.
    assert src["extension_array_types"], src
    assert all(
        t.startswith("_") and t.endswith(f":{bs.USER}")
        for t in src["extension_array_types"]
    ), src
    admin = await bs.admin()
    try:
        assert await admin.fetchval(
            "SELECT NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole "
            "FROM pg_roles WHERE rolname = $1",
            APP_ROLE,
        )
    finally:
        await admin.close()

    # Backup as the application role, with the real roles.toml.
    work = tmp_path / "work"
    result = await _backup(SRC, storage, work, tmp_path)
    assert result.status == "restorable", result
    assert result.findings == []
    document = bs.manifest(work)
    _assert_all_roles_mapped(document)
    schemas = {row[0]: row[1] for row in document["database"]["fingerprint"]["schemas"]}
    assert schemas["public"] == "pg_database_owner"

    # Restore with the real roles.toml and bootstrap_roles.sql (verification
    # against the manifest runs inside the restore).
    restored = await _restore(DST, tmp_path / "restored", tmp_path)
    assert restored.ok, (restored.reason, restored.problems)
    assert restored.files == 2

    dst = await _owners(DST)
    assert dst["database"] == {OWNER_ROLE}
    assert dst["public_schema"] == {"pg_database_owner"}
    assert dst["relations"] == {OWNER_ROLE}
    assert dst["types"] == {OWNER_ROLE}, dst
    assert dst["extension_array_types"] == src["extension_array_types"]
    admin = await bs.admin()
    try:
        # USAGE: the owner's privileges apply without SET ROLE (INHERIT).
        assert await admin.fetchval(
            "SELECT pg_has_role($1, $2, 'USAGE')", APP_ROLE, OWNER_ROLE
        )
    finally:
        await admin.close()

    # Standalone verification AS THE APPLICATION ROLE (it can read everything).
    problems = await verify_restore.verify(
        app_url(DST), document, roles(), tmp_path / "restored"
    )
    assert problems == []

    # The application role keeps working on the restored database: data,
    # DDL on restored (packly_owner-owned) objects, new objects in public,
    # and Alembic itself.
    conn = await asyncpg.connect(app_url(DST))
    try:
        await conn.execute(
            "INSERT INTO public.organizations (id, name, type) VALUES ($1, 'After', 'buyer')",
            uuid.uuid4(),
        )
        await conn.execute(
            "ALTER TABLE public.organizations ADD COLUMN bk_extra integer"
        )
        await conn.execute("ALTER TABLE public.organizations DROP COLUMN bk_extra")
        await conn.execute(
            "CREATE TABLE public.bk_after_restore (id integer PRIMARY KEY)"
        )
        assert (
            await conn.fetchval(
                "SELECT pg_get_userbyid(relowner) FROM pg_class "
                "WHERE oid = 'public.bk_after_restore'::regclass"
            )
            == APP_ROLE
        )
    finally:
        await conn.close()
    current = await _alembic(DST, "current")
    assert document["database"]["alembic_revision"] in current
    await _alembic(DST, "upgrade", "head")

    # A later backup of the restored database (mixed packly / packly_owner
    # ownership) is still clean: both names map to "owner".
    work2 = tmp_path / "work2"
    second = await _backup(DST, tmp_path / "restored", work2, tmp_path)
    assert second.status == "restorable", second
    _assert_all_roles_mapped(bs.manifest(work2))


async def test_negative_control_altering_the_public_schema_breaks_restore(
    clean_cluster, tmp_path
):
    storage = await _prepare_source(tmp_path, alter_public_schema=True)
    work = tmp_path / "work"
    result = await _backup(SRC, storage, work, tmp_path)
    assert result.status == "restorable", result
    schemas = {
        row[0]: row[1]
        for row in bs.manifest(work)["database"]["fingerprint"]["schemas"]
    }
    assert schemas["public"] == "owner"  # packly, mapped

    restored = await _restore(DST, tmp_path / "restored", tmp_path)
    assert not restored.ok
    assert restored.reason == "verification_failed", restored
    assert any(
        problem.startswith("schema schemas differs") for problem in restored.problems
    ), restored.problems
    conn = await bs.admin()
    try:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM pg_database WHERE datname LIKE 'packly_bk_prodinit_dst%'"
            )
            == 0
        )
    finally:
        await conn.close()
