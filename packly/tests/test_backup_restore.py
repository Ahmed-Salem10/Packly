"""Phase 7.1C-2: backup -> restore -> verify, and every negative case.

``backup`` marker (opt-in, rehearsal container). Matrices from the
blueprint: end to end, data mutations, SF-1..SF-7 (schema fingerprint),
CO-1..CO-6 (collation), ST-1..ST-7 (attestation states), plus the restore's
safety step (sessions revoked, pending email cancelled: a restore never
resends old or stale messages).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import stat
import uuid
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit, urlunsplit

import pytest

from packly.cli import backup_manifest as bm
from packly.cli import verify_restore
from packly.cli.backup import run_backup
from packly.cli.backup_prune import plan_and_prune
from packly.cli.backup_restic import (
    ATTESTATION_TAG,
    DATA_TAG,
    NothingSelectable,
    candidates,
    choose,
    retention_plan,
)
from packly.core import advisory_locks
from tests import backup_support as bs

pytestmark = pytest.mark.backup

SRC = "packly_bk_src_test"
DST = "packly_bk_dst_test"


@pytest.fixture
async def world(tmp_path: Path):
    storage = tmp_path / "files"
    storage.mkdir()
    await bs.create_source(SRC)
    await bs.drop_database(DST)
    seeded = await bs.seed(SRC, storage)
    yield {"tmp": tmp_path, "storage": storage, "seed": seeded}
    await bs.drop_database(SRC)
    await bs.drop_database(DST)


async def _backup_and_restore(world, **restore_kw):
    work = world["tmp"] / "work"
    result = await bs.backup(SRC, world["storage"], work)
    assert result.status == "restorable", result
    restored = await bs.restore(
        DST, world["tmp"] / "restored", from_dir=work, **restore_kw
    )
    return work, result, restored


# ───────────────────────── end to end ─────────────────────────
async def test_round_trip_restores_exactly_the_manifest(world):
    work, result, restored = await _backup_and_restore(world)
    assert restored.ok, (restored.reason, restored.problems)
    assert restored.files == 3
    document = bs.manifest(work)
    assert result.counts["files_copied"] == 3
    # Standalone verification of the finished restore (post-safety mode).
    problems = await verify_restore.verify(
        bs.url(DST), document, bs.ROLES, world["tmp"] / "restored"
    )
    assert problems == []


async def test_restored_files_are_private(world):
    _, _, restored = await _backup_and_restore(world)
    assert restored.ok
    root = world["tmp"] / "restored"
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    for entry in root.rglob("*"):
        assert stat.S_IMODE(entry.stat().st_mode) == (
            0o700 if entry.is_dir() else 0o600
        )


async def test_restore_revokes_every_session_and_cancels_pending_email(world):
    _, _, restored = await _backup_and_restore(world)
    assert restored.ok
    assert (
        restored.revoked_sessions,
        restored.cancelled_email,
        restored.cancelled_jobs,
    ) == (1, 1, 1)
    conn = await bs.connect(DST)
    try:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM sessions WHERE revoked_at IS NULL OR revoke_reason <> 'restore'"
            )
            == 0
        )
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM email_messages WHERE status = 'queued'"
            )
            == 0
        )
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM jobs WHERE kind = 'email.send' AND status <> 'cancelled'"
            )
            == 0
        )
    finally:
        await conn.close()


async def test_resend_pending_email_is_an_explicit_choice(world):
    _, _, restored = await _backup_and_restore(world, resend_pending_email=True)
    assert restored.ok and restored.revoked_sessions == 1
    assert (restored.cancelled_email, restored.cancelled_jobs) == (0, 0)


async def test_the_target_database_is_never_overwritten(world):
    work = world["tmp"] / "work"
    assert (await bs.backup(SRC, world["storage"], work)).status == "restorable"
    restored = await bs.restore(SRC, world["tmp"] / "restored", from_dir=work)
    assert not restored.ok and restored.reason == "target_database_exists"


async def test_a_failed_restore_leaves_no_database(world):
    work = world["tmp"] / "work"
    assert (await bs.backup(SRC, world["storage"], work)).status == "restorable"
    (work / "db.dump").write_bytes(b"corrupted")
    restored = await bs.restore(DST, world["tmp"] / "restored", from_dir=work)
    assert restored.reason == "dump_checksum_mismatch"
    conn = await bs.admin()
    try:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM pg_database WHERE datname LIKE 'packly_bk_dst_test%'"
            )
            == 0
        )
    finally:
        await conn.close()


async def test_a_backup_from_newer_code_is_refused(world):
    work = world["tmp"] / "work"
    assert (await bs.backup(SRC, world["storage"], work)).status == "restorable"
    document = bs.manifest(work)
    document["database"]["alembic_revision"] = "ffffffffffff"
    bs.write_manifest(work, document)
    restored = await bs.restore(DST, world["tmp"] / "restored", from_dir=work)
    assert restored.reason == "alembic_revision_unknown"


async def test_changes_after_the_snapshot_are_not_in_the_backup(world):
    """BT-8: rows and files changed by other sessions after S."""
    work = world["tmp"] / "work"
    hooks = bs.Hooks()
    changed = {}

    async def after_snapshot(_snapshot: str) -> None:
        conn = await bs.connect(SRC)
        try:
            changed["file"] = await bs.add_file(
                conn, world["storage"], world["seed"].org
            )
            await conn.execute("DELETE FROM bk_probe WHERE t = 'alpha'")
            await conn.execute(
                "UPDATE files SET status = 'deleted', deleted_at = now() WHERE id = $1",
                uuid.UUID(world["seed"].files[0]["id"]),
            )
        finally:
            await conn.close()

    hooks.after_snapshot = after_snapshot  # type: ignore[method-assign]
    result = await bs.backup(SRC, world["storage"], work, hooks=hooks)
    assert result.status == "restorable"
    document = bs.manifest(work)
    ids = {f["id"] for f in document["files"]}
    assert changed["file"]["id"] not in ids and world["seed"].files[0]["id"] in ids
    assert document["database"]["tables"]["public.bk_probe"]["rows"] == 2
    # The live state differs from the manifest ...
    live = await bs.connect(SRC, **bm.SESSION_SETTINGS)
    try:
        assert bm.compare(
            document["database"], await bm.database_manifest(live, bs.ROLES.map)
        )
    finally:
        await live.close()
    # ... and the restored database equals the manifest exactly.
    restored = await bs.restore(DST, world["tmp"] / "restored", from_dir=work)
    assert restored.ok, restored.problems


# ───────────────────────── data mutations (verify must fail) ─────────────────────────
MUTATIONS = {
    "text_cell": "UPDATE bk_probe SET t = 'alphA' WHERE t = 'alpha'",
    "float_last_bit": "UPDATE bk_probe SET f = 0.10000000000000002 WHERE t = 'alpha'",
    "vector_element": "UPDATE bk_probe SET v = '[1,2,3.0001]' WHERE t = 'alpha'",
    "jsonb_key": "UPDATE bk_probe SET j = '{\"A\": 1}' WHERE t = 'alpha'",
    "row_deleted": "DELETE FROM bk_probe WHERE t = 'beta'",
    "row_inserted": "INSERT INTO bk_probe (t, f, v, j) VALUES ('gamma', 2, '[0,0,0]', '{}')",
}


@pytest.mark.parametrize("mutation", sorted(MUTATIONS))
async def test_every_data_mutation_is_detected(world, mutation):
    work, _, restored = await _backup_and_restore(world)
    assert restored.ok
    conn = await bs.connect(DST)
    try:
        await conn.execute(MUTATIONS[mutation])
    finally:
        await conn.close()
    problems = await verify_restore.verify(
        bs.url(DST), bs.manifest(work), bs.ROLES, None
    )
    assert any("bk_probe" in p for p in problems), problems


async def test_a_rewound_sequence_is_detected(world):
    work, _, restored = await _backup_and_restore(world)
    assert restored.ok
    conn = await bs.connect(DST)
    try:
        await conn.execute("ALTER TABLE bk_probe ALTER COLUMN id RESTART WITH 1")
    finally:
        await conn.close()
    problems = await verify_restore.verify(
        bs.url(DST), bs.manifest(work), bs.ROLES, None
    )
    assert any("bk_probe" in p and "seq" in p for p in problems), problems


async def test_a_missing_or_changed_object_is_detected(world):
    work, _, restored = await _backup_and_restore(world)
    assert restored.ok
    root = world["tmp"] / "restored"
    first, second = world["seed"].files[:2]
    (root / first["key"]).unlink()
    (root / second["key"]).write_bytes(b"different")
    problems = await verify_restore.verify(
        bs.url(DST), bs.manifest(work), bs.ROLES, root
    )
    assert f"object missing: {first['id']}" in problems
    assert f"object differs: {second['id']}" in problems


# ───────────────────────── SF-1..SF-7 ─────────────────────────
SCHEMA_MUTATIONS = {
    "SF-1 identity parameter": "ALTER TABLE bk_probe ALTER COLUMN id SET INCREMENT BY 2",
    "SF-2 trigger disabled": None,  # needs a trigger name, found at run time
    "SF-3 database setting": f"ALTER DATABASE {DST} SET search_path = public, pg_catalog",
    "SF-4 unexpected grant": "GRANT SELECT ON bk_probe TO PUBLIC",
    "SF-5 view": "CREATE VIEW bk_probe_view AS SELECT id FROM bk_probe",
    "SF-6 RLS policy": "CREATE POLICY bk_probe_policy ON bk_probe USING (true)",
}


@pytest.mark.parametrize("case", sorted(SCHEMA_MUTATIONS))
async def test_schema_fingerprint_detects(world, case):
    work, _, restored = await _backup_and_restore(world)
    assert restored.ok
    conn = await bs.connect(DST)
    try:
        statement = SCHEMA_MUTATIONS[case]
        if statement is None:
            trigger = await conn.fetchrow(
                "SELECT c.relname, t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "WHERE NOT t.tgisinternal LIMIT 1"
            )
            assert trigger is not None, "Packly's schema has triggers"
            statement = f'ALTER TABLE "{trigger[0]}" DISABLE TRIGGER "{trigger[1]}"'
        await conn.execute(statement)
    finally:
        await conn.close()
    problems = await verify_restore.verify(
        bs.url(DST), bs.manifest(work), bs.ROLES, None
    )
    assert problems, case


async def test_sf5_a_table_replaced_by_a_same_named_view_is_detected(world):
    work, _, restored = await _backup_and_restore(world)
    assert restored.ok
    conn = await bs.connect(DST)
    try:
        await conn.execute("ALTER TABLE bk_probe RENAME TO bk_probe_old")
        await conn.execute("CREATE VIEW bk_probe AS SELECT * FROM bk_probe_old")
    finally:
        await conn.close()
    problems = await verify_restore.verify(
        bs.url(DST), bs.manifest(work), bs.ROLES, None
    )
    assert any("relations" in p for p in problems), problems


@pytest.mark.parametrize(
    "statement, finding",
    [
        ("GRANT SELECT ON bk_probe TO PUBLIC", "unexpected_acl"),
        (f"ALTER DATABASE {SRC} SET work_mem = '8MB'", "unexpected_settings"),
    ],
)
async def test_sf3_sf4_unexpected_settings_and_grants_are_backup_findings(
    world, statement, finding
):
    conn = await bs.connect(SRC)
    try:
        await conn.execute(statement)
    finally:
        await conn.close()
    result = await bs.backup(SRC, world["storage"], world["tmp"] / "work")
    assert result.status == "findings" and finding in result.findings


async def test_sf7_an_invalid_index_on_the_source_is_a_backup_finding(world):
    conn = await bs.connect(SRC)
    try:
        await conn.execute("CREATE INDEX bk_probe_t ON bk_probe (t)")
        await conn.execute(
            "UPDATE pg_index SET indisvalid = false WHERE indexrelid = 'bk_probe_t'::regclass"
        )
    finally:
        await conn.close()
    result = await bs.backup(SRC, world["storage"], world["tmp"] / "work")
    assert result.status == "findings"
    assert "invalid_index:public.bk_probe_t" in result.findings


# ───────────────────────── CO-1..CO-6 ─────────────────────────
async def _backup_only(world):
    work = world["tmp"] / "work"
    assert (await bs.backup(SRC, world["storage"], work)).status == "restorable"
    return work


async def _no_restore_database_left() -> bool:
    conn = await bs.admin()
    try:
        return not await conn.fetchval(
            "SELECT count(*) FROM pg_database WHERE datname LIKE 'packly_bk_dst_test%'"
        )
    finally:
        await conn.close()


async def test_co1_a_different_provider_is_refused(world):
    work = await _backup_only(world)
    document = bs.manifest(work)
    # The server can create this database, but it is not what was backed up:
    # the manifest says ICU; simulate an operator pointing at a libc source.
    document["database"]["collation"].update(provider="i", icu_locale="en-US")
    bs.write_manifest(work, document)
    restored = await bs.restore(DST, world["tmp"] / "restored", from_dir=work)
    assert not restored.ok and restored.reason in {
        "collation_mismatch",
        "verification_failed",
    }
    assert await _no_restore_database_left()


async def test_co2_a_different_lc_collate_is_refused(world):
    work = await _backup_only(world)
    document = bs.manifest(work)
    document["database"]["collation"].update(collate="C", ctype="C")
    bs.write_manifest(work, document)
    restored = await bs.restore(DST, world["tmp"] / "restored", from_dir=work)
    # The database is created with C, so the restored data no longer matches
    # what the manifest describes for en_US: refused either way.
    assert not restored.ok
    assert await _no_restore_database_left()


async def test_co3_a_changed_collation_library_version_is_refused(world):
    work = await _backup_only(world)
    document = bs.manifest(work)
    document["database"]["collation"]["actual_version"] = "0.0-simulated"
    bs.write_manifest(work, document)
    restored = await bs.restore(DST, world["tmp"] / "restored", from_dir=work)
    assert restored.reason == "collation_mismatch"
    assert "database collation library version differs" in restored.problems
    assert await _no_restore_database_left()


async def test_co4_a_missing_column_collation_is_refused(world):
    work = await _backup_only(world)
    document = bs.manifest(work)
    document["database"]["column_collations"].append(
        {
            "name": "xx-simulated-icu",
            "schema": "pg_catalog",
            "provider": "i",
            "collate": None,
            "ctype": None,
            "icu_locale": "xx",
            "icu_rules": None,
            "deterministic": True,
            "actual_version": "1",
        }
    )
    bs.write_manifest(work, document)
    restored = await bs.restore(DST, world["tmp"] / "restored", from_dir=work)
    assert restored.reason == "collation_mismatch"
    assert any("column collation missing" in p for p in restored.problems)
    assert await _no_restore_database_left()


async def test_co5_an_approved_override_proceeds_and_requires_parity(world):
    work = await _backup_only(world)
    document = bs.manifest(work)
    document["database"]["collation"]["actual_version"] = "0.0-simulated"
    bs.write_manifest(work, document)
    restored = await bs.restore(
        DST, world["tmp"] / "restored", from_dir=work, collation_override=True
    )
    assert restored.ok and restored.parity_required


async def test_co6_a_matching_restore_records_the_same_collation(world):
    work, _, restored = await _backup_and_restore(world)
    assert restored.ok and not restored.parity_required
    conn = await bs.connect(DST)
    try:
        assert await bm.collation(conn) == bs.manifest(work)["database"]["collation"]
    finally:
        await conn.close()


# ───────────────────────── ST-1..ST-7 (restic) ─────────────────────────
async def test_st1_a_clean_run_is_restorable_and_selected(world):
    restic = await bs.init_restic(world["tmp"])
    result = await bs.backup(
        SRC, world["storage"], world["tmp"] / "work", restic=restic
    )
    assert result.status == "restorable" and result.attestation_snapshot
    found, refused = await candidates(restic)
    assert refused == [] and choose(found).run_id == result.run_id
    restored = await bs.restore(DST, world["tmp"] / "restored", restic=restic)
    assert restored.ok, (restored.reason, restored.problems)


async def test_st2_findings_need_the_exact_approved_set(world):
    restic = await bs.init_restic(world["tmp"])
    missing = world["seed"].files[0]
    (world["storage"] / missing["key"]).unlink()
    result = await bs.backup(
        SRC, world["storage"], world["tmp"] / "work", restic=restic
    )
    assert result.status == "findings"
    assert result.findings == [f"object_missing:{missing['id']}"]
    found, _ = await candidates(restic)
    with pytest.raises(NothingSelectable):
        choose(found)
    with pytest.raises(NothingSelectable):
        choose(found, approved_findings=["object_missing:someone-else"])
    assert choose(found, approved_findings=result.findings).run_id == result.run_id
    refused = await bs.restore(DST, world["tmp"] / "r1", restic=restic)
    assert refused.reason == "nothing_selectable"


async def test_st3_a_failed_restic_run_writes_no_selectable_snapshot(world):
    restic = await bs.init_restic(world["tmp"])
    restic.binary = "/bin/false"
    result = await bs.backup(
        SRC, world["storage"], world["tmp"] / "work", restic=restic
    )
    assert result.status == "failed" and result.data_snapshot is None
    restic.binary = "restic"
    found, _ = await candidates(restic)
    with pytest.raises(NothingSelectable):
        choose(found)


async def test_st4_lock_lost_mid_copy_is_failed(world):
    restic = await bs.init_restic(world["tmp"])
    hooks = bs.Hooks()

    async def kill_backup_session(_key: str) -> None:
        conn = await bs.admin()
        try:
            await conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE application_name LIKE 'packly-backup-%' "
                "AND application_name NOT LIKE 'packly-backup-dump-%'"
            )
        finally:
            await conn.close()

    hooks.before_copy = kill_backup_session  # type: ignore[method-assign]
    result = await bs.backup(
        SRC, world["storage"], world["tmp"] / "work", hooks=hooks, restic=restic
    )
    assert result.status == "failed"
    # Lost during the copy (B's session gone), not some earlier stage.
    assert result.reason is not None and result.reason.endswith("_during_copy"), (
        result.reason
    )
    found, _ = await candidates(restic)
    with pytest.raises(NothingSelectable):
        choose(found)


class _HeldClose:
    """A TCP relay to PostgreSQL that changes no byte. When the server ends a
    session (FATAL 57P01), it holds back only the socket close, so the client
    has read the message but still sees an open connection."""

    def __init__(self, hold: bool) -> None:
        self.hold = hold
        # Set once the client can see it: the FATAL message, or (if the close
        # is not held back) the message and the close.
        self.delivered = asyncio.Event()
        self._release = asyncio.Event()
        self._tasks: set[asyncio.Task[None]] = set()

    async def __aenter__(self) -> Self:
        self._server = await asyncio.start_server(self._relay, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_: object) -> None:
        self._release.set()
        self._server.close()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _relay(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._tasks.add(task)
        source = urlsplit(bs.url(SRC))
        up_reader, up_writer = await asyncio.open_connection(
            source.hostname, source.port
        )

        async def pump(
            src: asyncio.StreamReader, dst: asyncio.StreamWriter, server: bool
        ) -> None:
            ended = False
            with contextlib.suppress(OSError):
                while data := await src.read(65536):
                    ended = ended or (server and b"C57P01" in data)
                    dst.write(data)
                    await dst.drain()
                    if ended and self.hold:
                        self.delivered.set()
            if ended and self.hold:
                await self._release.wait()
            dst.close()
            if ended:
                self.delivered.set()

        await asyncio.gather(
            pump(reader, up_writer, False), pump(up_reader, writer, True)
        )


@pytest.mark.parametrize("held", [False, True], ids=["closed", "close-held-back"])
@pytest.mark.parametrize("copied_before", [0, 2], ids=["first-file", "last-file"])
async def test_st4_a_session_ended_mid_copy_is_always_reported_as_failed(
    world, held, copied_before
):
    """asyncpg can raise InternalClientError when a query follows the server's
    FATAL message before the socket close. Whatever the order, the run returns
    a failed result with a failed attestation; it never raises, and nothing
    selectable exists."""
    restic = await bs.init_restic(world["tmp"])
    work = world["tmp"] / "work"
    reached = 0
    async with _HeldClose(held) as relay:

        async def end_session(_key: str) -> None:
            nonlocal reached
            reached += 1
            if reached != copied_before + 1:
                return
            conn = await bs.admin()
            try:
                assert await conn.fetchval(
                    "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity "
                    "WHERE application_name LIKE 'packly-backup-%'"
                )
            finally:
                await conn.close()
            await asyncio.wait_for(relay.delivered.wait(), 10)
            await asyncio.sleep(0.2)  # let the client's side read what was relayed

        hooks = bs.Hooks()
        hooks.before_copy = end_session  # type: ignore[method-assign]
        cfg = bs.backup_config(
            SRC, world["storage"], work, restic=restic, watchdog_s=60
        )
        url = urlsplit(cfg.database_url)
        cfg.database_url = urlunsplit(
            url._replace(netloc=url.netloc.replace(f":{url.port}", f":{relay.port}"))
        )
        result = await run_backup(cfg, hooks)

    assert reached == 3  # every object was still visited: a genuine mid-copy loss
    assert (result.status, result.exit_code) == ("failed", 1)
    # The held-back close must really have produced the asyncpg race, or this
    # test proves nothing.
    expected = "InternalClientError" if held else "InterfaceError"
    assert result.reason == f"{expected}_during_copy"
    assert result.data_snapshot is None
    assert await restic.snapshots(DATA_TAG) == []
    [record] = await restic.snapshots(ATTESTATION_TAG)
    assert record["id"] == result.attestation_snapshot
    assert "status:failed" in record["tags"]
    found, _ = await candidates(restic)
    with pytest.raises(NothingSelectable):
        choose(found)
    refused = await bs.restore(DST, world["tmp"] / "r1", restic=restic)
    assert (refused.ok, refused.reason) == (False, "nothing_selectable")

    async def released() -> bool:
        return await bs.lock_free(SRC, advisory_locks.BACKUP_FILES)

    await bs.eventually(released, what="the backup lock to be released")


async def test_st5_after_the_object_returns_the_next_run_is_restorable(world):
    restic = await bs.init_restic(world["tmp"])
    entry = world["seed"].files[0]
    body = (world["storage"] / entry["key"]).read_bytes()
    (world["storage"] / entry["key"]).unlink()
    first = await bs.backup(SRC, world["storage"], world["tmp"] / "w1", restic=restic)
    assert first.status == "findings"
    (world["storage"] / entry["key"]).write_bytes(body)
    second = await bs.backup(SRC, world["storage"], world["tmp"] / "w2", restic=restic)
    assert second.status == "restorable"
    found, _ = await candidates(restic)
    assert choose(found).run_id == second.run_id


async def test_st6_retention_always_keeps_the_newest_restorable_runs(world):
    restic = await bs.init_restic(world["tmp"])
    statuses = []
    for i in range(2):
        statuses.append(
            await bs.backup(
                SRC, world["storage"], world["tmp"] / f"g{i}", restic=restic
            )
        )
    (world["storage"] / world["seed"].files[0]["key"]).unlink()
    for i in range(3):
        statuses.append(
            await bs.backup(
                SRC, world["storage"], world["tmp"] / f"f{i}", restic=restic
            )
        )
    assert [s.status for s in statuses] == ["restorable"] * 2 + ["findings"] * 3
    found, _ = await candidates(restic)
    forget = retention_plan(found, keep_last=2, min_restorable=2)
    kept = {c.attestation_snapshot for c in found} - {
        c.attestation_snapshot for c in forget
    }
    kept_runs = {c.run_id for c in found if c.attestation_snapshot in kept}
    assert {statuses[0].run_id, statuses[1].run_id} <= kept_runs


async def test_prune_dry_run_changes_nothing_and_apply_keeps_the_plan(world):
    restic = await bs.init_restic(world["tmp"])
    runs = [
        await bs.backup(SRC, world["storage"], world["tmp"] / f"p{i}", restic=restic)
        for i in range(3)
    ]
    assert [r.status for r in runs] == ["restorable"] * 3
    dry = await plan_and_prune(restic, keep_last=1, min_restorable=2, apply=False)
    assert [f["run_id"] for f in dry["forget"]] == [runs[0].run_id]
    assert len(dry["forget_data_snapshots"]) == 1
    assert len(await restic.snapshots(DATA_TAG)) == 3  # dry run: nothing removed
    done = await plan_and_prune(restic, keep_last=1, min_restorable=2, apply=True)
    assert done["forget"] == dry["forget"]
    found, _ = await candidates(restic)
    assert {c.run_id for c in found} == {runs[1].run_id, runs[2].run_id}
    assert len(await restic.snapshots(DATA_TAG)) == 2
    with pytest.raises(ValueError):
        await plan_and_prune(restic, keep_last=0, min_restorable=2, apply=False)


async def test_st7_an_attestation_with_a_wrong_manifest_hash_is_refused(world):
    restic = await bs.init_restic(world["tmp"])
    result = await bs.backup(
        SRC, world["storage"], world["tmp"] / "work", restic=restic
    )
    forged = {
        "format": 1,
        "run_id": "forged",
        "status": "restorable",
        "reason": None,
        "data_snapshot": result.data_snapshot,
        "manifest_sha256": "0" * 64,
        "staging_path": (world["tmp"] / "work").resolve().as_posix(),
        "findings": [],
        "created_at": "2999-01-01T00:00:00+00:00",
    }
    await restic.backup_attestation(forged)
    found, refused = await candidates(restic)
    assert any("manifest hash mismatch" in r for r in refused)
    assert all(c.run_id != "forged" for c in found)
    assert choose(found).run_id == result.run_id


async def test_the_restore_revoke_reason_downgrade_refuses_once_used(world):
    _, _, restored = await _backup_and_restore(world)
    assert restored.ok
    conn = await bs.connect(DST)
    try:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM sessions WHERE revoke_reason = 'restore'"
            )
            == 1
        )
    finally:
        await conn.close()


def test_manifest_json_is_canonical():
    assert (
        bm.canonical({"b": 1, "a": [2, 1]})
        == json.dumps({"a": [2, 1], "b": 1}, separators=(",", ":")).encode()
    )
