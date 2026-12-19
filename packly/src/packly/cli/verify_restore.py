"""Phase 7.1C-2: verify a restored database and file volume against a manifest.

    python -m packly.cli.verify_restore --manifest manifest.json --files-root /data/files

READ-ONLY: one connection with ``default_transaction_read_only``, one
REPEATABLE READ READ ONLY transaction. Configuration from the environment:
``PACKLY_VERIFY_DATABASE_URL`` (libpq URL, password via ``PGPASSFILE``) and
``PACKLY_BACKUP_ROLES``.

Exit 0 only if:

* every table's row count and checksum equal the manifest (after a restore,
  three tables are changed ON PURPOSE by the restore's safety step and are
  compared by row count plus the safety invariants instead; ``--exact``
  compares them byte for byte, as the restore itself does before that step);
* the schema fingerprint, settings and ACLs are equal, extensions are equal
  or newer, no index is invalid, the Alembic revision is equal;
* the database collation and every column collation (with its actual
  library version) equal the manifest, unless ``--collation-override`` names
  an approval record (then the report says ``parity_required``);
* no sequence would hand out a value that a restored row already has;
* every active file's object exists with the same size and SHA-256.

The report holds names, counts and ids only.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import asyncpg  # type: ignore[import-untyped]

from packly.cli import backup_manifest as bm
from packly.cli.backup_roles import RoleConfig, load_roles

# Tables the restore's safety step changes on purpose (sessions revoked,
# pending email cancelled); compared by row count and invariant.
SAFETY_TABLES = ("public.sessions", "public.email_messages", "public.jobs")
COLLATION_KEYS = ("encoding", "provider", "collate", "ctype", "icu_locale", "icu_rules")


def collation_problems(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    problems = [
        f"database collation {key} differs"
        for key in COLLATION_KEYS
        if expected.get(key) != actual.get(key)
    ]
    if expected.get("actual_version") != actual.get("actual_version"):
        problems.append("database collation library version differs")
    return problems


def column_collation_problems(
    expected: list[dict[str, Any]], actual: list[dict[str, Any]]
) -> list[str]:
    def key(entry: dict[str, Any]) -> tuple[str, str]:
        return entry["schema"], entry["name"]

    act = {key(e): e for e in actual}
    problems = []
    for entry in expected:
        other = act.get(key(entry))
        if other is None:
            problems.append(
                f"column collation missing: {entry['schema']}.{entry['name']}"
            )
        elif any(entry[k] != other[k] for k in entry if k != "actual_version"):
            problems.append(
                f"column collation differs: {entry['schema']}.{entry['name']}"
            )
        elif entry.get("actual_version") != other.get("actual_version"):
            problems.append(
                f"column collation library version differs: {entry['schema']}.{entry['name']}"
            )
    for k in sorted(set(act) - {key(e) for e in expected}):
        problems.append(f"unexpected column collation: {k[0]}.{k[1]}")
    return problems


async def safety_problems(conn: asyncpg.Connection) -> list[str]:
    problems = []
    if await conn.fetchval(
        "SELECT count(*) FROM public.sessions WHERE revoked_at IS NULL"
    ):
        problems.append("live sessions after restore")
    if await conn.fetchval(
        "SELECT count(*) FROM public.email_messages WHERE status = 'queued'"
    ):
        problems.append("queued email after restore")
    if await conn.fetchval(
        "SELECT count(*) FROM public.jobs WHERE kind = 'email.send' "
        "AND status IN ('queued', 'running')"
    ):
        problems.append("pending email jobs after restore")
    return problems


def file_problems(root: Path, files: list[dict[str, Any]]) -> list[str]:
    problems = []
    for entry in files:
        path = root / entry["key"]
        digest, size = hashlib.sha256(), 0
        try:
            with open(path, "rb") as handle:
                while chunk := handle.read(1024 * 1024):
                    digest.update(chunk)
                    size += len(chunk)
        except FileNotFoundError:
            problems.append(f"object missing: {entry['id']}")
            continue
        if size != entry["size"] or digest.hexdigest() != entry["sha256"]:
            problems.append(f"object differs: {entry['id']}")
    return problems


async def verify_database(
    conn: asyncpg.Connection,
    manifest: dict[str, Any],
    roles: RoleConfig,
    *,
    exact: bool,
    collation_override: bool,
    canon: bm.Canonicalizer | None = None,
) -> list[str]:
    expected = manifest["database"]
    actual = await bm.database_manifest(conn, roles.map, canon)
    if not exact:
        exp_tables = dict(expected["tables"])
        act_tables = dict(actual["tables"])
        for name in SAFETY_TABLES:
            if name in exp_tables and name in act_tables:
                act_tables[name] = {
                    **act_tables[name],
                    "sha256": exp_tables[name]["sha256"],
                }
        expected = {**expected, "tables": exp_tables}
        actual = {**actual, "tables": act_tables}
    problems = bm.compare(expected, actual)
    problems += await bm.sequence_violations(conn, expected["sequences"])
    if not collation_override:
        problems += collation_problems(expected["collation"], actual["collation"])
        problems += column_collation_problems(
            expected["column_collations"], actual["column_collations"]
        )
    if not exact:
        problems += await safety_problems(conn)
    return problems


async def verify(
    database_url: str,
    manifest: dict[str, Any],
    roles: RoleConfig,
    files_root: Path | None,
    *,
    exact: bool = False,
    collation_override: bool = False,
) -> list[str]:
    conn = await asyncpg.connect(
        database_url,
        server_settings={
            **bm.SESSION_SETTINGS,
            "application_name": "packly-verify-restore",
            "default_transaction_read_only": "on",
        },
    )
    # The canonical-form connection (bm.Canonicalizer) creates temporary
    # objects only, in a transaction that is always rolled back.
    canon_conn = await asyncpg.connect(
        database_url,
        server_settings={
            **bm.SESSION_SETTINGS,
            "application_name": "packly-verify-restore-canon",
        },
    )
    try:
        async with (
            bm.Canonicalizer(canon_conn) as canon,
            conn.transaction(isolation="repeatable_read", readonly=True),
        ):
            problems = await verify_database(
                conn,
                manifest,
                roles,
                exact=exact,
                collation_override=collation_override,
                canon=canon,
            )
    finally:
        await canon_conn.close()
        await conn.close()
    if files_root is not None:
        problems += await asyncio.to_thread(
            file_problems, files_root, manifest["files"]
        )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="packly.cli.verify_restore")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--files-root", type=Path)
    parser.add_argument("--exact", action="store_true")
    parser.add_argument("--collation-override", type=Path, metavar="APPROVAL")
    args = parser.parse_args(argv)
    try:
        url = os.environ["PACKLY_VERIFY_DATABASE_URL"]
        roles = load_roles(Path(os.environ["PACKLY_BACKUP_ROLES"]))
    except KeyError as missing:
        print(json.dumps({"event": "verify_refused", "missing": str(missing)}))
        return 1
    if args.collation_override is not None and not args.collation_override.is_file():
        print(
            json.dumps({"event": "verify_refused", "reason": "approval_record_missing"})
        )
        return 1
    manifest = json.loads(args.manifest.read_bytes())
    problems = asyncio.run(
        verify(
            url,
            manifest,
            roles,
            args.files_root,
            exact=args.exact,
            collation_override=args.collation_override is not None,
        )
    )
    print(
        json.dumps(
            {
                "event": "verify_finished",
                "ok": not problems,
                "problems": problems,
                "parity_required": args.collation_override is not None,
                "tables": len(manifest["database"]["tables"]),
                "files": len(manifest["files"]),
            },
            sort_keys=True,
        )
    )
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
