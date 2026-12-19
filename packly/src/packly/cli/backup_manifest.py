"""Phase 7.1C-2: the backup manifest, computed from one database state.

Shared by the backup (computed inside the exported snapshot S, so it
describes exactly the state ``pg_dump --snapshot=S`` writes) and by
``verify_restore`` (computed from the restored database and compared).

Everything here is read-only and uses one raw asyncpg connection with fixed
session settings (``SESSION_SETTINGS``), so the canonical COPY text of a row
is the same on any server with the same data:

* ``tables``: per table, the row count and the SHA-256 of
  ``COPY (SELECT <columns> ORDER BY <key>) TO STDOUT``. Ordering never
  depends on the database collation (text keys sort ``COLLATE "C"``).
* ``fingerprint``: per object category, a sorted list of IDENTITY TUPLES
  (blueprint "Inventory guards identify objects"): a stable qualified name
  plus every behaviour-defining property, or the SHA-256 of its canonical
  definition. Never counts, never OIDs. Objects that belong to an extension
  are excluded (the extension identity is checked separately).
* ``extensions``, ``settings`` (``pg_db_role_setting``), ``acls`` (every
  non-default ACL, role names mapped to LOGICAL names), ``collation`` and
  ``column_collations``, ``sequences`` (the sequence invariant) and
  ``invalid_indexes`` (a backup finding).

Role names are never compared directly: ``RoleMap`` maps each actual role to
its logical name (``deploy/backup/roles.toml``), so a restore into a cluster
whose roles are named differently still compares equal. An unmapped role
stays visible as ``?<name>`` and therefore never matches silently.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Self

import asyncpg  # type: ignore[import-untyped]

MANIFEST_FORMAT = 1

# Fixed per-session settings for every manifest connection: the canonical
# COPY text of a value must not depend on server or client defaults.
SESSION_SETTINGS: dict[str, str] = {
    "extra_float_digits": "3",
    "DateStyle": "ISO, YMD",
    "IntervalStyle": "postgres",
    "TimeZone": "UTC",
    "bytea_output": "hex",
    "client_encoding": "UTF8",
    "standard_conforming_strings": "on",
    "search_path": "pg_catalog",
}

_SYSTEM_SCHEMAS = "('pg_catalog', 'information_schema')"
_USER_NS = (
    f"n.nspname NOT IN {_SYSTEM_SCHEMAS} AND n.nspname NOT LIKE 'pg\\_toast%' "
    "AND n.nspname NOT LIKE 'pg\\_temp%'"
)


def _not_extension_member(catalog: str, oid_expr: str) -> str:
    return (
        "NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = "
        f"'{catalog}'::regclass AND d.objid = {oid_expr} AND d.deptype = 'e')"
    )


def sha(text: str | None) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


@dataclass(frozen=True)
class RoleMap:
    """Actual role name -> logical name; PostgreSQL's own roles map to themselves."""

    logical: Mapping[str, str] = field(default_factory=dict)

    def __call__(self, actual: str | None) -> str:
        if actual is None or actual == "":
            return "PUBLIC"
        if actual in self.logical:
            return self.logical[actual]
        if actual.startswith("pg_"):
            return actual
        return f"?{actual}"


_ACL_ITEM = re.compile(
    r'^(?P<grantee>"(?:[^"]|"")*"|[^=]*)=(?P<privs>[^/]*)/(?P<grantor>.*)$'
)


def _unquote_role(name: str) -> str:
    if name.startswith('"') and name.endswith('"'):
        return name[1:-1].replace('""', '"')
    return name


def normalize_acl(items: Iterable[str] | None, roles: RoleMap) -> list[str]:
    """An ACL as sorted ``grantee=privs/grantor`` with logical role names."""
    out = []
    for item in items or ():
        match = _ACL_ITEM.match(item)
        if match is None:
            out.append(f"?unparsed:{item}")
            continue
        grantee = roles(_unquote_role(match["grantee"]))
        grantor = roles(_unquote_role(match["grantor"]))
        out.append(f"{grantee}={match['privs']}/{grantor}")
    return sorted(out)


# ───────────────────────── tables ─────────────────────────
@dataclass(frozen=True)
class Table:
    schema: str
    name: str
    columns: tuple[str, ...]
    order_by: str

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.name}"

    def copy_query(self) -> str:
        cols = ", ".join(quote_ident(c) for c in self.columns)
        rel = f"{quote_ident(self.schema)}.{quote_ident(self.name)}"
        return f"SELECT {cols} FROM {rel} AS t ORDER BY {self.order_by}"


async def list_tables(conn: asyncpg.Connection) -> list[Table]:
    rows = await conn.fetch(
        f"""
        SELECT c.oid, n.nspname, c.relname
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind = 'r' AND {_USER_NS}
          AND {_not_extension_member("pg_class", "c.oid")}
        ORDER BY n.nspname, c.relname
        """
    )
    tables = []
    for row in rows:
        cols = await conn.fetch(
            """
            SELECT a.attname, a.attcollation <> 0 AS collatable
            FROM pg_attribute a
            WHERE a.attrelid = $1 AND a.attnum > 0 AND NOT a.attisdropped
            ORDER BY a.attnum
            """,
            row["oid"],
        )
        pk = await conn.fetch(
            """
            SELECT a.attname, a.attcollation <> 0 AS collatable
            FROM pg_index i
            JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord) ON true
            JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.attnum
            WHERE i.indrelid = $1 AND i.indisprimary
            ORDER BY k.ord
            """,
            row["oid"],
        )
        if pk:
            order = ", ".join(
                quote_ident(r["attname"]) + (' COLLATE "C"' if r["collatable"] else "")
                for r in pk
            )
        else:
            # No key: order by the row's own canonical text, as bytes.
            order = "convert_to(t::text, 'UTF8')"
        tables.append(
            Table(
                row["nspname"],
                row["relname"],
                tuple(c["attname"] for c in cols),
                order,
            )
        )
    return tables


async def table_digest(conn: asyncpg.Connection, table: Table) -> dict[str, Any]:
    digest = hashlib.sha256()
    rows = 0

    async def sink(chunk: bytes) -> None:
        nonlocal rows
        digest.update(chunk)
        rows += chunk.count(b"\n")

    await conn.copy_from_query(table.copy_query(), output=sink, format="text")
    return {"rows": rows, "sha256": digest.hexdigest()}


async def table_digests(conn: asyncpg.Connection) -> dict[str, dict[str, Any]]:
    return {t.qualified: await table_digest(conn, t) for t in await list_tables(conn)}


# ───────────────────────── sequences ─────────────────────────
async def sequence_invariant(conn: asyncpg.Connection) -> list[dict[str, Any]]:
    """Each owned or identity sequence with the max of its column (in this state)."""
    rows = await conn.fetch(
        f"""
        SELECT sn.nspname AS seq_schema, s.relname AS seq_name,
               tn.nspname AS tab_schema, t.relname AS tab_name, a.attname
        FROM pg_depend d
        JOIN pg_class s ON s.oid = d.objid AND s.relkind = 'S'
        JOIN pg_namespace sn ON sn.oid = s.relnamespace
        JOIN pg_class t ON t.oid = d.refobjid
        JOIN pg_namespace tn ON tn.oid = t.relnamespace
        JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = d.refobjsubid
        JOIN pg_namespace n ON n.oid = s.relnamespace
        WHERE d.classid = 'pg_class'::regclass AND d.deptype IN ('a', 'i') AND {_USER_NS}
        ORDER BY 1, 2
        """
    )
    out = []
    for r in rows:
        rel = f"{quote_ident(r['tab_schema'])}.{quote_ident(r['tab_name'])}"
        top = await conn.fetchval(
            f"SELECT max({quote_ident(r['attname'])})::text FROM {rel}"
        )
        out.append(
            {
                "sequence": f"{r['seq_schema']}.{r['seq_name']}",
                "column": f"{r['tab_schema']}.{r['tab_name']}.{r['attname']}",
                "max": top,
            }
        )
    return out


async def sequence_violations(
    conn: asyncpg.Connection, expected: list[dict[str, Any]]
) -> list[str]:
    """Sequences whose next value would collide with a restored row."""
    bad = []
    for entry in expected:
        if entry["max"] is None:
            continue
        schema, name = entry["sequence"].split(".", 1)
        # Read the sequence relation itself: pg_sequences has no is_called
        # column (and hides last_value until the first nextval()).
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = $1 AND c.relname = $2 AND c.relkind = 'S'",
            schema,
            name,
        )
        if not exists:
            bad.append(entry["sequence"])
            continue
        row = await conn.fetchrow(
            f"SELECT last_value, is_called FROM {quote_ident(schema)}.{quote_ident(name)}"
        )
        if row is None:
            bad.append(entry["sequence"])
            continue
        next_value = int(row["last_value"]) + (1 if row["is_called"] else 0)
        if next_value <= int(entry["max"]):
            bad.append(entry["sequence"])
    return bad


# ───────────────────────── canonical expressions ─────────────────────────
_QUOTED_OR_BARE = r'(?:"(?:[^"]|"")*"|[^\s."]+)'
_INDEX_HEAD = re.compile(
    rf"^CREATE (?:UNIQUE )?INDEX {_QUOTED_OR_BARE} ON (?P<only>ONLY )?"
    rf"{_QUOTED_OR_BARE}\.{_QUOTED_OR_BARE} USING "
)


class Canonicalizer:
    """PostgreSQL's own fixed point of a check constraint or index definition.

    The deparsed text of some expressions is not stable across one dump and
    restore: ``s IN ('a', 'b')`` on a ``varchar`` column reads back as
    ``ANY ((ARRAY['a'::character varying, ...])::text[])`` where it was
    created, and as ``ANY (ARRAY[('a'::character varying)::text, ...])`` once
    restored; parsing it again changes nothing more. So both sides hash the
    text after ONE reparse: the definition is added to an empty temporary
    copy of its table (``LIKE``) and read back.

    It runs on a SEPARATE connection to the same database (the manifest's own
    connection is a read-only snapshot), inside one transaction that is
    always rolled back: only temporary objects are created, and none
    survives. A definition that cannot be reparsed keeps its raw text, so a
    difference fails closed (the restore is refused, never wrongly accepted).
    """

    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn
        self._tables: dict[tuple[str, str], str | None] = {}
        self._counter = 0
        self._transaction: Any = None

    async def __aenter__(self) -> Self:
        self._transaction = self._conn.transaction()
        await self._transaction.start()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._transaction.rollback()

    def _name(self, prefix: str) -> str:
        self._counter += 1
        return f"_packly_canon_{prefix}{self._counter}"

    async def _attempt(self, statement: Any, fallback: str) -> str:
        try:
            async with self._conn.transaction():  # a savepoint
                result = await statement()
        except asyncpg.PostgresError:
            return fallback
        return result if isinstance(result, str) else fallback

    async def _copy(self, schema: str, table: str) -> str | None:
        key = (schema, table)
        if key not in self._tables:
            name = self._name("t")

            async def create() -> str:
                await self._conn.execute(
                    f"CREATE TEMP TABLE {name} (LIKE {quote_ident(schema)}.{quote_ident(table)})"
                )
                return name

            made = await self._attempt(create, "")
            self._tables[key] = made or None
        return self._tables[key]

    async def check(self, schema: str, table: str, definition: str) -> str:
        copy = await self._copy(schema, table)
        if copy is None:
            return definition
        name = self._name("c")

        async def reparse() -> str:
            await self._conn.execute(
                f"ALTER TABLE pg_temp.{copy} ADD CONSTRAINT {name} {definition}"
            )
            return await self._conn.fetchval(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = $1::regclass AND conname = $2",
                f"pg_temp.{copy}",
                name,
            )

        return await self._attempt(reparse, definition)

    async def index(
        self, schema: str, table: str, definition: str, *, unique: bool
    ) -> str:
        head = _INDEX_HEAD.match(definition)
        copy = await self._copy(schema, table)
        if head is None or copy is None:
            return definition
        name = self._name("i")
        flags = ("UNIQUE " if unique else "") + (head["only"] or "")

        async def reparse() -> str:
            await self._conn.execute(
                f"CREATE {'UNIQUE ' if unique else ''}INDEX {name} ON pg_temp.{copy} "
                f"USING {definition[head.end() :]}"
            )
            again: str = await self._conn.fetchval(
                "SELECT pg_get_indexdef($1::regclass)", f"pg_temp.{name}"
            )
            tail = _INDEX_HEAD.match(again)
            return flags + again[tail.end() :] if tail else again

        return await self._attempt(reparse, definition)


# ───────────────────────── schema fingerprint ─────────────────────────
def _rows(records: Iterable[asyncpg.Record]) -> list[list[Any]]:
    out = [[_plain(v) for v in r.values()] for r in records]
    return sorted(out, key=lambda r: json.dumps(r, sort_keys=True))


def _rows_plain(rows: Iterable[list[Any]]) -> list[list[Any]]:
    out = [[_plain(v) for v in r] for r in rows]
    return sorted(out, key=lambda r: json.dumps(r, sort_keys=True))


def _plain(value: Any) -> Any:
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if value is None or isinstance(value, (bool, int, str)):
        return value
    return str(value)


async def fingerprint(
    conn: asyncpg.Connection, roles: RoleMap, canon: Canonicalizer | None = None
) -> dict[str, list[list[Any]]]:
    fp: dict[str, list[list[Any]]] = {}

    relations = await conn.fetch(
        f"""
        SELECT n.nspname, c.relname, c.relkind::text, c.relpersistence::text,
               coalesce(array_to_string(c.reloptions, ','), ''), c.relreplident::text,
               c.relrowsecurity, c.relforcerowsecurity, c.relispartition,
               pg_get_userbyid(c.relowner) AS owner,
               CASE WHEN c.relkind IN ('v', 'm') THEN pg_get_viewdef(c.oid) END AS viewdef
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S', 'c') AND {_USER_NS}
          AND {_not_extension_member("pg_class", "c.oid")}
        """
    )
    fp["relations"] = _rows_mapped(relations, owner_index=9, sha_index=10, roles=roles)

    fp["columns"] = _rows(
        await conn.fetch(
            f"""
            SELECT n.nspname || '.' || c.relname AS rel, a.attname,
                   row_number() OVER (PARTITION BY a.attrelid ORDER BY a.attnum)::int AS position,
                   format_type(a.atttypid, a.atttypmod), a.attnotnull,
                   a.attidentity::text, a.attgenerated::text,
                   encode(sha256(convert_to(coalesce(pg_get_expr(ad.adbin, ad.adrelid), ''),
                                            'UTF8')), 'hex'),
                   coalesce(co.collname, '')
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_attrdef ad ON ad.adrelid = a.attrelid AND ad.adnum = a.attnum
            LEFT JOIN pg_collation co ON co.oid = a.attcollation AND a.attcollation <> 0
            WHERE a.attnum > 0 AND NOT a.attisdropped
              AND c.relkind IN ('r', 'p', 'v', 'm', 'f') AND {_USER_NS}
              AND {_not_extension_member("pg_class", "c.oid")}
            """
        )
    )

    fp["identity_sequences"] = _rows(
        await conn.fetch(
            f"""
            SELECT tn.nspname || '.' || t.relname || '.' || a.attname AS col,
                   format_type(s.seqtypid, NULL), s.seqstart, s.seqincrement,
                   s.seqmin, s.seqmax, s.seqcache, s.seqcycle
            FROM pg_sequence s
            JOIN pg_depend d ON d.objid = s.seqrelid AND d.classid = 'pg_class'::regclass
                 AND d.deptype IN ('a', 'i')
            JOIN pg_class t ON t.oid = d.refobjid
            JOIN pg_namespace tn ON tn.oid = t.relnamespace
            JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = d.refobjsubid
            JOIN pg_class sc ON sc.oid = s.seqrelid
            JOIN pg_namespace n ON n.oid = sc.relnamespace
            WHERE {_USER_NS}
            """
        )
    )

    # Check constraints and expression/partial indexes are hashed in their
    # CANONICAL form (see Canonicalizer): PostgreSQL's deparse of some
    # expressions is not stable across one dump and restore.
    constraints = await conn.fetch(
        f"""
        SELECT coalesce(n.nspname || '.' || c.relname, 'type:' || format_type(con.contypid, NULL)),
               con.conname, pg_get_constraintdef(con.oid), con.convalidated,
               con.contype = 'c' AND con.conrelid <> 0 AS reparse,
               n.nspname, c.relname
        FROM pg_constraint con
        JOIN pg_namespace n ON n.oid = con.connamespace
        LEFT JOIN pg_class c ON c.oid = con.conrelid
        WHERE {_USER_NS} AND {_not_extension_member("pg_constraint", "con.oid")}
        """
    )
    fp["constraints"] = _rows_plain(
        [
            [
                r[0],
                r[1],
                sha(
                    await canon.check(r[5], r[6], r[2])
                    if canon is not None and r[4]
                    else r[2]
                ),
                r[3],
            ]
            for r in constraints
        ]
    )

    indexes = await conn.fetch(
        f"""
        SELECT n.nspname || '.' || t.relname, ic.relname, pg_get_indexdef(i.indexrelid),
               i.indexprs IS NOT NULL OR i.indpred IS NOT NULL AS reparse,
               n.nspname, t.relname, i.indisunique
        FROM pg_index i
        JOIN pg_class ic ON ic.oid = i.indexrelid
        JOIN pg_class t ON t.oid = i.indrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE {_USER_NS} AND {_not_extension_member("pg_class", "ic.oid")}
        """
    )
    fp["indexes"] = _rows_plain(
        [
            [
                r[0],
                r[1],
                sha(
                    await canon.index(r[4], r[5], r[2], unique=r[6])
                    if canon is not None and r[3]
                    else r[2]
                ),
            ]
            for r in indexes
        ]
    )

    fp["triggers"] = _rows(
        await conn.fetch(
            f"""
            SELECT n.nspname || '.' || c.relname, tg.tgname, tg.tgenabled::text,
                   encode(sha256(convert_to(pg_get_triggerdef(tg.oid), 'UTF8')), 'hex')
            FROM pg_trigger tg
            JOIN pg_class c ON c.oid = tg.tgrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE NOT tg.tgisinternal AND {_USER_NS}
            """
        )
    )

    functions = await conn.fetch(
        f"""
        SELECT n.nspname, p.proname, pg_get_function_identity_arguments(p.oid),
               p.prokind::text,
               CASE WHEN p.prokind IN ('f', 'p') THEN pg_get_functiondef(p.oid)
                    ELSE p.prosrc END AS def,
               pg_get_userbyid(p.proowner) AS owner
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE {_USER_NS} AND {_not_extension_member("pg_proc", "p.oid")}
        """
    )
    fp["functions"] = sorted(
        [[r[0], r[1], r[2], r[3], sha(r[4]), roles(r[5])] for r in functions],
        key=lambda r: json.dumps(r),
    )

    types = await conn.fetch(
        f"""
        SELECT n.nspname, t.typname, t.typtype::text,
               concat_ws('|', format_type(t.typbasetype, t.typtypmod), t.typnotnull::text,
                         t.typdefault,
                         (SELECT string_agg(e.enumlabel, ',' ORDER BY e.enumsortorder)
                          FROM pg_enum e WHERE e.enumtypid = t.oid),
                         (SELECT string_agg(pg_get_constraintdef(c.oid), ';' ORDER BY c.conname)
                          FROM pg_constraint c WHERE c.contypid = t.oid)) AS def,
               pg_get_userbyid(t.typowner) AS owner
        FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE t.typtype IN ('d', 'e', 'r', 'm') AND {_USER_NS}
          AND {_not_extension_member("pg_type", "t.oid")}
        """
    )
    fp["types"] = sorted(
        [[r[0], r[1], r[2], sha(r[3]), roles(r[4])] for r in types],
        key=lambda r: json.dumps(r),
    )

    fp["rules"] = sorted(
        [
            [r[0], r[1], r[2], sha(r[3])]
            for r in await conn.fetch(
                f"""
                SELECT schemaname, tablename, rulename, definition FROM pg_rules
                WHERE schemaname NOT IN {_SYSTEM_SCHEMAS}
                """
            )
        ]
    )

    policies = await conn.fetch(
        f"""
        SELECT schemaname, tablename, policyname, permissive, roles::text[], cmd,
               coalesce(qual, ''), coalesce(with_check, '')
        FROM pg_policies WHERE schemaname NOT IN {_SYSTEM_SCHEMAS}
        """
    )
    fp["policies"] = sorted(
        [
            [
                r[0],
                r[1],
                r[2],
                r[3],
                sorted(roles(x) for x in r[4]),
                r[5],
                sha(r[6] + "|" + r[7]),
            ]
            for r in policies
        ],
        key=lambda r: json.dumps(r),
    )

    fp["statistics"] = sorted(
        [
            [r[0], r[1], sha(r[2])]
            for r in await conn.fetch(
                f"""
                SELECT n.nspname, s.stxname, pg_get_statisticsobjdef(s.oid)
                FROM pg_statistic_ext s JOIN pg_namespace n ON n.oid = s.stxnamespace
                WHERE {_USER_NS}
                """
            )
        ]
    )
    fp["event_triggers"] = _rows(
        await conn.fetch(
            "SELECT evtname, evtevent, evtenabled::text, evtfoid::regproc::text, "
            "coalesce(array_to_string(evttags, ','), '') FROM pg_event_trigger"
        )
    )
    fp["publications"] = _rows(
        await conn.fetch(
            "SELECT pubname, puballtables, pubinsert, pubupdate, pubdelete, pubtruncate "
            "FROM pg_publication"
        )
    )

    schemas = await conn.fetch(
        f"""
        SELECT n.nspname, pg_get_userbyid(n.nspowner) AS owner, n.nspacl::text[] AS acl
        FROM pg_namespace n WHERE {_USER_NS}
          AND {_not_extension_member("pg_namespace", "n.oid")}
        """
    )
    fp["schemas"] = sorted(
        [[r[0], roles(r[1]), normalize_acl(r[2], roles)] for r in schemas],
        key=lambda r: json.dumps(r),
    )
    return fp


def _rows_mapped(
    records: Iterable[asyncpg.Record],
    *,
    owner_index: int,
    sha_index: int,
    roles: RoleMap,
) -> list[list[Any]]:
    out = []
    for r in records:
        values = [_plain(v) for v in r.values()]
        values[owner_index] = roles(values[owner_index])
        values[sha_index] = (
            sha(values[sha_index]) if values[sha_index] is not None else ""
        )
        out.append(values)
    return sorted(out, key=lambda r: json.dumps(r, sort_keys=True))


# ───────────────────────── extensions, settings, ACLs ─────────────────────────
async def extensions(conn: asyncpg.Connection) -> list[list[str]]:
    return _rows(
        await conn.fetch(
            "SELECT e.extname, e.extversion, n.nspname FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname <> 'plpgsql'"
        )
    )


async def settings(conn: asyncpg.Connection, roles: RoleMap) -> list[list[Any]]:
    """``pg_db_role_setting`` for this database and for the mapped roles."""
    rows = await conn.fetch(
        """
        SELECT CASE WHEN s.setdatabase = 0 THEN '' ELSE '<database>' END AS db,
               coalesce(r.rolname, '') AS role, s.setconfig
        FROM pg_db_role_setting s
        LEFT JOIN pg_roles r ON r.oid = s.setrole
        WHERE s.setdatabase = (SELECT oid FROM pg_database WHERE datname = current_database())
           OR (s.setdatabase = 0 AND r.rolname = ANY($1::text[]))
        """,
        list(roles.logical),
    )
    return sorted(
        [
            [
                r["db"],
                roles(r["role"]) if r["role"] else "",
                sorted(r["setconfig"] or []),
            ]
            for r in rows
        ],
        key=lambda r: json.dumps(r),
    )


async def acls(conn: asyncpg.Connection, roles: RoleMap) -> list[list[Any]]:
    """Every user object with a NON-DEFAULT ACL (NULL means default)."""
    rows = await conn.fetch(
        f"""
        SELECT 'relation' AS kind, n.nspname || '.' || c.relname AS name, c.relacl::text[] AS acl
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relacl IS NOT NULL AND {_USER_NS}
          AND {_not_extension_member("pg_class", "c.oid")}
        UNION ALL
        SELECT 'column', n.nspname || '.' || c.relname || '.' || a.attname, a.attacl::text[]
        FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE a.attacl IS NOT NULL AND {_USER_NS}
        UNION ALL
        SELECT 'function', n.nspname || '.' || p.proname || '(' ||
               pg_get_function_identity_arguments(p.oid) || ')', p.proacl::text[]
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE p.proacl IS NOT NULL AND {_USER_NS}
          AND {_not_extension_member("pg_proc", "p.oid")}
        UNION ALL
        SELECT 'type', n.nspname || '.' || t.typname, t.typacl::text[]
        FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE t.typacl IS NOT NULL AND {_USER_NS}
        UNION ALL
        SELECT 'default_acl', coalesce(n.nspname, '') || ':' || d.defaclobjtype::text ||
               ':' || pg_get_userbyid(d.defaclrole), d.defaclacl::text[]
        FROM pg_default_acl d LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace
        """
    )
    out = []
    for r in rows:
        name = r["name"]
        if r["kind"] == "default_acl":
            schema, objtype, role = name.split(":", 2)
            name = f"{schema}:{objtype}:{roles(role)}"
        out.append([r["kind"], name, normalize_acl(r["acl"], roles)])
    return sorted(out, key=lambda r: json.dumps(r))


async def invalid_indexes(conn: asyncpg.Connection) -> list[str]:
    rows = await conn.fetch(
        f"""
        SELECT n.nspname || '.' || ic.relname AS name
        FROM pg_index i JOIN pg_class ic ON ic.oid = i.indexrelid
        JOIN pg_namespace n ON n.oid = ic.relnamespace
        WHERE (NOT i.indisvalid OR NOT i.indisready) AND {_USER_NS}
        ORDER BY 1
        """
    )
    return [r["name"] for r in rows]


# ───────────────────────── collation ─────────────────────────
async def collation(conn: asyncpg.Connection) -> dict[str, Any]:
    row = await conn.fetchrow(
        """
        SELECT pg_encoding_to_char(encoding) AS encoding, datlocprovider::text AS provider,
               datcollate AS collate, datctype AS ctype, daticulocale AS icu_locale,
               daticurules AS icu_rules, datcollversion AS recorded_version,
               pg_database_collation_actual_version(oid) AS actual_version
        FROM pg_database WHERE datname = current_database()
        """
    )
    assert row is not None
    return dict(row)


async def column_collations(conn: asyncpg.Connection) -> list[dict[str, Any]]:
    rows = await conn.fetch(
        f"""
        SELECT DISTINCT co.collname AS name, cn.nspname AS schema,
               co.collprovider::text AS provider, co.collcollate AS collate,
               co.collctype AS ctype, co.colliculocale AS icu_locale,
               co.collicurules AS icu_rules, co.collisdeterministic AS deterministic,
               pg_collation_actual_version(co.oid) AS actual_version
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_collation co ON co.oid = a.attcollation
        JOIN pg_namespace cn ON cn.oid = co.collnamespace
        WHERE a.attnum > 0 AND NOT a.attisdropped AND co.collname <> 'default' AND {_USER_NS}
        ORDER BY 1, 2
        """
    )
    return [dict(r) for r in rows]


# ───────────────────────── the whole manifest (database part) ─────────────────────────
async def database_manifest(
    conn: asyncpg.Connection, roles: RoleMap, canon: Canonicalizer | None = None
) -> dict[str, Any]:
    """Everything above, in this connection's current snapshot. ``canon``
    (a second connection to the same database) makes check constraints and
    expression or partial indexes comparable across a dump and restore;
    every caller that compares two manifests passes one."""
    revision = None
    if await conn.fetchval("SELECT to_regclass('public.alembic_version') IS NOT NULL"):
        revision = await conn.fetchval("SELECT version_num FROM public.alembic_version")
    return {
        "server_version": await conn.fetchval("SHOW server_version_num"),
        "alembic_revision": revision,
        "tables": await table_digests(conn),
        "sequences": await sequence_invariant(conn),
        "fingerprint": await fingerprint(conn, roles, canon),
        "extensions": await extensions(conn),
        "settings": await settings(conn, roles),
        "acls": await acls(conn, roles),
        "invalid_indexes": await invalid_indexes(conn),
        "collation": await collation(conn),
        "column_collations": await column_collations(conn),
    }


def canonical(document: Mapping[str, Any]) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")


def manifest_sha256(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical(document)).hexdigest()


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.\-]", text))


def compare(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> list[str]:
    """Differences between a manifest's database part and a restored state.

    Returns stable, content-free descriptions (names and counts only, never
    row data). Extension versions may be EQUAL OR NEWER on the target; every
    other part must be equal.
    """
    problems: list[str] = []
    exp_tables, act_tables = expected["tables"], actual["tables"]
    for name in sorted(set(exp_tables) | set(act_tables)):
        if name not in act_tables:
            problems.append(f"table missing: {name}")
        elif name not in exp_tables:
            problems.append(f"unexpected table: {name}")
        elif exp_tables[name]["rows"] != act_tables[name]["rows"]:
            problems.append(
                f"row count differs: {name} ({exp_tables[name]['rows']} != "
                f"{act_tables[name]['rows']})"
            )
        elif exp_tables[name]["sha256"] != act_tables[name]["sha256"]:
            problems.append(f"checksum differs: {name}")
    exp_fp, act_fp = expected["fingerprint"], actual["fingerprint"]
    for category in sorted(set(exp_fp) | set(act_fp)):
        exp_items = {json.dumps(x, sort_keys=True) for x in exp_fp.get(category, [])}
        act_items = {json.dumps(x, sort_keys=True) for x in act_fp.get(category, [])}
        missing, extra = exp_items - act_items, act_items - exp_items
        if missing or extra:
            names = sorted({_label(x) for x in missing | extra})
            problems.append(
                f"schema {category} differs: {len(missing)} missing, {len(extra)} "
                f"unexpected ({', '.join(names[:5])})"
            )
    exp_ext = {e[0]: e for e in expected["extensions"]}
    act_ext = {e[0]: e for e in actual["extensions"]}
    for name, (_, version, schema) in exp_ext.items():
        if name not in act_ext:
            problems.append(f"extension missing: {name}")
        elif act_ext[name][2] != schema:
            problems.append(f"extension schema differs: {name}")
        elif _version_tuple(act_ext[name][1]) < _version_tuple(version):
            problems.append(f"extension older than the backup: {name}")
    for name in sorted(set(act_ext) - set(exp_ext)):
        problems.append(f"unexpected extension: {name}")
    if expected["settings"] != actual["settings"]:
        problems.append("database or role settings differ")
    if expected["acls"] != actual["acls"]:
        problems.append("privileges (ACLs) differ")
    if actual["invalid_indexes"]:
        problems.append(f"invalid indexes: {', '.join(actual['invalid_indexes'])}")
    if expected["alembic_revision"] != actual["alembic_revision"]:
        problems.append("alembic revision differs")
    return problems


def _label(item_json: str) -> str:
    item = json.loads(item_json)
    if isinstance(item, list) and item:
        head = [str(v) for v in item[:2] if isinstance(v, str)]
        return ".".join(head) if head else str(item[0])
    return str(item)
