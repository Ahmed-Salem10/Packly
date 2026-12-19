"""Phase 7.1C-2: restore a backup into a NEW database and a NEW file volume.

    python -m packly.cli.restore --database packly --files-target /restore/files \
        [--run RUN_ID] [--from-dir DIR] [--allow-findings APPROVAL.json] \
        [--collation-override APPROVAL.json] [--resend-pending-email]

The API and the worker must be stopped. Configuration from the environment:
``PACKLY_RESTORE_ADMIN_URL`` (libpq URL of an administrative connection to
the target cluster; password via ``PGPASSFILE``), ``PACKLY_BACKUP_ROLES``,
and the restic variables unless ``--from-dir`` names an already restored
staging directory.

Steps (blueprint PR-4), each failing closed:

1. select the backup: the newest ``restorable`` attestation whose manifest
   hash matches (``findings`` only with ``--allow-findings`` naming exactly
   that finding set; ``failed`` never); check the dump's SHA-256;
2. bootstrap the roles (``deploy/backup/bootstrap_roles.sql``; no password);
3. create an EMPTY staging database ``<database>__restoring_<run>`` with the
   manifest's exact encoding, provider, locale, character type and ICU
   settings, then compare them and the ACTUAL collation library version, and
   every built-in column collation the data uses: any difference drops the
   staging database and fails (``--collation-override`` proceeds and marks
   the report ``parity_required``). The target name must not exist;
4. create the extensions, at the manifest's version or newer;
5. ``pg_restore --exit-on-error --single-transaction --no-owner
   --no-privileges --role=<owner>`` with the extension entries filtered out;
6. re-apply settings and grants (none today: roles.toml), ``ANALYZE``;
7. the Alembic revision must be the manifest's and known to this image;
8. restore the files into the empty target (directories 0700, files 0600,
   as the running user: UID 10001 in the backup image);
9. verify EXACTLY against the manifest (``verify_restore``);
10. safety, in one transaction: revoke EVERY session (reason ``restore``),
    and cancel every queued email message and pending ``email.send`` job,
    so a restore never resends old or stale security messages (sign-in codes
    live in Redis and are never restored); ``--resend-pending-email`` keeps
    the pending email, as a deliberate decision;
11. rename the staging database to the target name: the application can
    connect only to a database that completed every step above.

Exit 0 on success; 1 on any failure (the staging database is dropped).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import asyncpg  # type: ignore[import-untyped]

from packly.cli import backup_manifest as bm
from packly.cli import verify_restore
from packly.cli.backup_restic import (
    NothingSelectable,
    Processes,
    ProcessFailed,
    Restic,
    candidates,
    choose,
)
from packly.cli.backup_roles import RoleConfig, load_roles

ROOT = Path(__file__).resolve().parents[3]
BOOTSTRAP_SQL_CANDIDATES = (
    Path("/app/deploy/backup/bootstrap_roles.sql"),
    ROOT.parent / "deploy" / "backup" / "bootstrap_roles.sql",
)


class RestoreFailed(RuntimeError):
    def __init__(self, reason: str, problems: list[str] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.problems = problems or []


@dataclass
class RestoreConfig:
    admin_url: str
    database: str
    files_target: Path
    roles: RoleConfig
    restic: Restic | None = None
    from_dir: Path | None = None
    run_id: str | None = None
    approved_findings: list[str] | None = None
    collation_override: bool = False
    resend_pending_email: bool = False
    pg_restore: str = "pg_restore"
    psql: str = "psql"
    bootstrap_sql: Path | None = None
    processes: Processes = field(default_factory=Processes)


@dataclass
class RestoreResult:
    ok: bool
    reason: str | None = None
    problems: list[str] = field(default_factory=list)
    run_id: str | None = None
    parity_required: bool = False
    revoked_sessions: int = 0
    cancelled_email: int = 0
    cancelled_jobs: int = 0
    files: int = 0


def database_url(admin_url: str, database: str) -> str:
    parts = urlsplit(admin_url)
    return urlunsplit(parts._replace(path="/" + database))


def _ident(name: str) -> str:
    return bm.quote_ident(name)


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _bootstrap_sql(cfg: RestoreConfig) -> Path:
    for path in ([cfg.bootstrap_sql] if cfg.bootstrap_sql else []) + list(
        BOOTSTRAP_SQL_CANDIDATES
    ):
        if path.is_file():
            return path
    raise RestoreFailed("bootstrap_sql_missing")


async def run_restore(cfg: RestoreConfig) -> RestoreResult:
    result = RestoreResult(ok=False)
    staging_db: str | None = None
    stage = "fetch"
    workspace = Path(tempfile.mkdtemp(prefix="packly-restore-"))
    os.chmod(workspace, 0o700)
    try:
        source, result.run_id = await _fetch(cfg, workspace)
        manifest = json.loads((source / "manifest.json").read_bytes())
        if _sha256(source / "db.dump") != manifest["dump"]["sha256"]:
            raise RestoreFailed("dump_checksum_mismatch")
        if (
            manifest["findings"]
            and cfg.approved_findings is None
            and cfg.from_dir is not None
        ):
            raise RestoreFailed("backup_has_findings")
        staging_db = f"{cfg.database}__restoring_{(result.run_id or 'x')[:8]}"
        stage = "check_targets"
        await _check_targets(cfg, staging_db)
        stage = "bootstrap"
        await _bootstrap(cfg)
        stage = "create_database"
        result.parity_required = await _create_database(cfg, staging_db, manifest)
        staging_url = database_url(cfg.admin_url, staging_db)
        stage = "extensions"
        await _extensions(staging_url, manifest)
        stage = "pg_restore"
        await _pg_restore(cfg, staging_url, source / "db.dump", workspace)
        stage = "settings"
        await _settings_and_analyze(staging_url, cfg)
        _check_alembic(manifest)
        stage = "files"
        result.files = await asyncio.to_thread(
            _restore_files, source / "files", cfg.files_target, manifest["files"]
        )
        stage = "verify"
        problems = await verify_restore.verify(
            staging_url,
            manifest,
            cfg.roles,
            cfg.files_target,
            exact=True,
            collation_override=cfg.collation_override,
        )
        if problems:
            raise RestoreFailed("verification_failed", problems)
        stage = "safety"
        await _safety(staging_url, cfg, result)
        stage = "rename"
        await _rename(cfg, staging_db)
        staging_db = None
        result.ok = True
    except RestoreFailed as error:
        result.reason, result.problems = error.reason, error.problems
    except NothingSelectable:
        result.reason = "nothing_selectable"
    except ProcessFailed as error:
        result.reason = f"{error.what.replace(' ', '_')}_failed"
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError) as error:
        # The stage, never the message (it can quote data).
        result.reason = f"{type(error).__name__}_during_{stage}"
    finally:
        await cfg.processes.stop_all()
        if staging_db is not None:
            await _drop(cfg, staging_db)
        shutil.rmtree(workspace, ignore_errors=True)
    return result


async def _fetch(cfg: RestoreConfig, workspace: Path) -> tuple[Path, str | None]:
    if cfg.from_dir is not None:
        manifest = json.loads((cfg.from_dir / "manifest.json").read_bytes())
        if manifest["findings"] and cfg.approved_findings is None:
            raise RestoreFailed("backup_has_findings")
        if manifest["findings"] and sorted(set(manifest["findings"])) != sorted(
            set(cfg.approved_findings or [])
        ):
            raise RestoreFailed("findings_not_approved")
        return cfg.from_dir, manifest["run_id"]
    if cfg.restic is None:
        raise RestoreFailed("no_backup_source")
    found, _refused = await candidates(cfg.restic)
    chosen = choose(found, run_id=cfg.run_id, approved_findings=cfg.approved_findings)
    target = workspace / "backup"
    await cfg.restic.restore_folder(chosen.data_snapshot, chosen.staging_path, target)
    if _sha256(target / "manifest.json") != chosen.manifest_sha256:
        raise RestoreFailed("manifest_hash_mismatch")
    return target, chosen.run_id


async def _admin(cfg: RestoreConfig) -> asyncpg.Connection:
    return await asyncpg.connect(
        cfg.admin_url, server_settings={"application_name": "packly-restore"}
    )


async def _check_targets(cfg: RestoreConfig, staging_db: str) -> None:
    conn = await _admin(cfg)
    try:
        existing = await conn.fetch(
            "SELECT datname FROM pg_database WHERE datname = ANY($1::text[])",
            [cfg.database, staging_db],
        )
    finally:
        await conn.close()
    if existing:
        raise RestoreFailed("target_database_exists")
    if cfg.files_target.exists() and any(cfg.files_target.iterdir()):
        raise RestoreFailed("files_target_not_empty")


async def _bootstrap(cfg: RestoreConfig) -> None:
    login = cfg.roles.login[0] if cfg.roles.login else ""
    await cfg.processes.run(
        "psql bootstrap_roles",
        [
            cfg.psql,
            "--no-psqlrc",
            "--quiet",
            "--set=ON_ERROR_STOP=1",
            f"--set=owner={cfg.roles.owner}",
            f"--set=login={login}",
            f"--file={_bootstrap_sql(cfg)}",
            f"--dbname={cfg.admin_url}",
        ],
    )


async def _create_database(
    cfg: RestoreConfig, name: str, manifest: dict[str, Any]
) -> bool:
    """Create the empty staging database; True if collation parity is overridden."""
    want = manifest["database"]["collation"]
    options = [
        f"OWNER {_ident(cfg.roles.owner)}",
        "TEMPLATE template0",
        f"ENCODING {_literal(want['encoding'])}",
        f"LOCALE_PROVIDER {'icu' if want['provider'] == 'i' else 'libc'}",
        f"LC_COLLATE {_literal(want['collate'])}",
        f"LC_CTYPE {_literal(want['ctype'])}",
    ]
    if want["provider"] == "i":
        options.append(f"ICU_LOCALE {_literal(want['icu_locale'])}")
        if want.get("icu_rules"):
            options.append(f"ICU_RULES {_literal(want['icu_rules'])}")
    conn = await _admin(cfg)
    try:
        try:
            await conn.execute(f"CREATE DATABASE {_ident(name)} " + " ".join(options))
        except asyncpg.PostgresError as error:
            # An unknown locale or provider on this server: refused, nothing created.
            raise RestoreFailed("collation_unavailable") from error
    finally:
        await conn.close()
    target = await asyncpg.connect(database_url(cfg.admin_url, name))
    try:
        problems = verify_restore.collation_problems(want, await bm.collation(target))
        builtin = await target.fetch(
            """
            SELECT co.collname AS name, n.nspname AS schema, co.collprovider::text AS provider,
                   co.collcollate AS collate, co.collctype AS ctype,
                   co.colliculocale AS icu_locale, co.collicurules AS icu_rules,
                   co.collisdeterministic AS deterministic,
                   pg_collation_actual_version(co.oid) AS actual_version
            FROM pg_collation co JOIN pg_namespace n ON n.oid = co.collnamespace
            WHERE n.nspname = 'pg_catalog'
            """
        )
        wanted = [
            c
            for c in manifest["database"]["column_collations"]
            if c["schema"] == "pg_catalog"
        ]
        have = [
            dict(r)
            for r in builtin
            if (r["schema"], r["name"]) in {(c["schema"], c["name"]) for c in wanted}
        ]
        problems += verify_restore.column_collation_problems(wanted, have)
    finally:
        await target.close()
    if problems and not cfg.collation_override:
        raise RestoreFailed("collation_mismatch", problems)
    return bool(problems) or cfg.collation_override


async def _extensions(url: str, manifest: dict[str, Any]) -> None:
    conn = await asyncpg.connect(url)
    try:
        for name, version, schema in manifest["database"]["extensions"]:
            await conn.execute(
                f"CREATE EXTENSION IF NOT EXISTS {_ident(name)} SCHEMA {_ident(schema)}"
            )
            have = await conn.fetchval(
                "SELECT extversion FROM pg_extension WHERE extname = $1", name
            )
            if bm._version_tuple(have) < bm._version_tuple(version):
                raise RestoreFailed(f"extension_too_old:{name}")
    finally:
        await conn.close()


async def _pg_restore(
    cfg: RestoreConfig, url: str, dump: Path, workspace: Path
) -> None:
    listing = workspace / "restore.list"
    _, out, _ = await cfg.processes.run(
        "pg_restore --list", [cfg.pg_restore, "--list", str(dump)]
    )
    kept = [
        line
        for line in out.decode("utf-8").splitlines()
        if not (" EXTENSION " in line or "COMMENT - EXTENSION" in line)
    ]
    listing.write_text("\n".join(kept) + "\n", encoding="utf-8")
    await cfg.processes.run(
        "pg_restore",
        [
            cfg.pg_restore,
            "--exit-on-error",
            "--single-transaction",
            "--no-owner",
            "--no-privileges",
            f"--role={cfg.roles.owner}",
            f"--use-list={listing}",
            f"--dbname={url}",
            str(dump),
        ],
        stderr_file=workspace / "pg_restore.err",
    )


async def _settings_and_analyze(url: str, cfg: RestoreConfig) -> None:
    conn = await asyncpg.connect(url)
    try:
        # Settings and grants as code (roles.toml); none are expected today, so
        # nothing is re-applied. A non-empty expectation must be applied here
        # before verification can pass.
        if cfg.roles.expected_settings or cfg.roles.expected_acls:
            raise RestoreFailed("settings_or_grants_reapply_not_implemented")
        await conn.execute("ANALYZE")
    finally:
        await conn.close()


def _check_alembic(manifest: dict[str, Any]) -> None:
    revision = manifest["database"]["alembic_revision"]
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    for ini in (Path("/app/alembic.ini"), ROOT / "alembic.ini"):
        if ini.is_file():
            script = ScriptDirectory.from_config(Config(str(ini)))
            break
    else:
        raise RestoreFailed("alembic_config_missing")
    try:
        known = script.get_revision(revision) is not None
    except Exception:  # noqa: BLE001 - an unknown revision raises various errors
        known = False
    if not known:
        # A backup from NEWER code than this image: never downgrade, never guess.
        raise RestoreFailed("alembic_revision_unknown")


def _restore_files(source: Path, target: Path, files: list[dict[str, Any]]) -> int:
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(target, 0o700)
    count = 0
    for entry in files:
        src = source / entry["key"]
        dst = target / entry["key"]
        dst.parent.mkdir(mode=0o700, exist_ok=True)
        if not src.is_file():
            continue  # reported by verification (only possible with approved findings)
        with open(src, "rb") as reader, open(dst, "xb") as writer:
            os.chmod(dst, 0o600)
            shutil.copyfileobj(reader, writer, 1024 * 1024)
        count += 1
    return count


async def _safety(url: str, cfg: RestoreConfig, result: RestoreResult) -> None:
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            result.revoked_sessions = int(
                (
                    await conn.execute(
                        "UPDATE public.sessions SET revoked_at = now(), revoke_reason = 'restore' "
                        "WHERE revoked_at IS NULL"
                    )
                ).split()[-1]
            )
            if not cfg.resend_pending_email:
                result.cancelled_email = int(
                    (
                        await conn.execute(
                            "UPDATE public.email_messages SET status = 'cancelled', "
                            "last_error_code = 'restored_from_backup' WHERE status = 'queued'"
                        )
                    ).split()[-1]
                )
                result.cancelled_jobs = int(
                    (
                        await conn.execute(
                            "UPDATE public.jobs SET status = 'cancelled', finished_at = now(), "
                            "lease_until = NULL, locked_by = NULL, "
                            "last_error_code = 'restored_from_backup' "
                            "WHERE kind = 'email.send' AND status IN ('queued', 'running')"
                        )
                    ).split()[-1]
                )
    finally:
        await conn.close()


async def _rename(cfg: RestoreConfig, staging_db: str) -> None:
    conn = await _admin(cfg)
    try:
        await conn.execute(
            f"ALTER DATABASE {_ident(staging_db)} RENAME TO {_ident(cfg.database)}"
        )
    finally:
        await conn.close()


async def _drop(cfg: RestoreConfig, name: str) -> None:
    with contextlib.suppress(Exception):
        conn = await _admin(cfg)
        try:
            await conn.execute(f"DROP DATABASE IF EXISTS {_ident(name)} WITH (FORCE)")
        finally:
            await conn.close()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _approval(path: Path | None, key: str) -> Any:
    """An approval record: JSON with ``approved_by``, ``reason`` and ``key``."""
    if path is None:
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    if not record.get("approved_by") or not record.get("reason"):
        raise RestoreFailed("approval_record_incomplete")
    return record.get(key, True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="packly.cli.restore")
    parser.add_argument("--database", required=True)
    parser.add_argument("--files-target", type=Path, required=True)
    parser.add_argument("--run")
    parser.add_argument("--from-dir", type=Path)
    parser.add_argument("--allow-findings", type=Path, metavar="APPROVAL")
    parser.add_argument("--collation-override", type=Path, metavar="APPROVAL")
    parser.add_argument("--resend-pending-email", action="store_true")
    args = parser.parse_args(argv)
    try:
        admin_url = os.environ["PACKLY_RESTORE_ADMIN_URL"]
        roles = load_roles(Path(os.environ["PACKLY_BACKUP_ROLES"]))
        findings = _approval(args.allow_findings, "findings")
        override = _approval(args.collation_override, "collation_override")
    except (KeyError, RestoreFailed) as error:
        print(json.dumps({"event": "restore_refused", "reason": str(error)}))
        return 1
    processes = Processes()
    cfg = RestoreConfig(
        admin_url=admin_url,
        database=args.database,
        files_target=args.files_target,
        roles=roles,
        restic=None if args.from_dir else Restic(processes),
        from_dir=args.from_dir,
        run_id=args.run,
        approved_findings=list(findings) if findings is not None else None,
        collation_override=bool(override),
        resend_pending_email=args.resend_pending_email,
        processes=processes,
    )
    result = asyncio.run(run_restore(cfg))
    print(
        json.dumps(
            {"event": "restore_finished", **result.__dict__},
            sort_keys=True,
            default=str,
        )
    )
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
