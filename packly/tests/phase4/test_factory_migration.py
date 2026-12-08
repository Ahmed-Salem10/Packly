"""M1 (a2b8d4f0c6e1) on realistic legacy data, against the TEST DB.

The migration's own downgrade() and upgrade() run inside the test's outer
transaction, which is always rolled back (PostgreSQL DDL is transactional),
so the test DB ends at head as it started. The Alembic round trip itself
runs in CI (scripts/migrate_test_db.py).
"""

import importlib.util
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / "a2b8d4f0c6e1_factory_profile.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("m1_for_test", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m1 = _load()

# original text -> expected (code or None, result)
LEGACY = {
    "Cairo": ("cairo", "exact"),
    "  القاهرة  ": ("cairo", "exact"),
    "GIZA": ("giza", "exact"),
    "الجيزه": ("giza", "alias"),
    "alex": ("alexandria", "alias"),
    "\tGiza \n": ("giza", "exact"),  # tabs/newlines count as whitespace
    "Kafr  El   Sheikh": ("kafr_el_sheikh", "exact"),  # inner runs collapse
    "Cairoo": (None, "unmatched"),  # a typo: never fuzzy-matched
    "Nasr City": (None, "unmatched"),  # a district, not a governorate
    "": (None, "unmatched"),
}


async def _run(db_session, fn):
    conn = await db_session.connection()

    def go(sync_conn):
        with Operations.context(MigrationContext.configure(connection=sync_conn)):
            fn()

    await conn.run_sync(go)


async def test_upgrade_preserves_rows_archives_every_value_and_never_guesses(
    db_session,
):
    existing = await db_session.scalar(sa.text("SELECT count(*) FROM factories"))
    if existing:
        pytest.skip("test DB holds committed factories; M1 downgrade would refuse")
    await _run(db_session, m1.downgrade)

    ids: dict[str, uuid.UUID] = {}
    for n, original in enumerate(LEGACY):
        fid = uuid.uuid4()
        ids[original] = fid
        await db_session.execute(
            sa.text(
                "INSERT INTO factories (id, name, governorate, wa_phone, kind, active,"
                " response_rate, avg_reply_min)"
                " VALUES (:i, :n, :g, :p, 'factory', :a, 0.5, 12)"
            ),
            {
                "i": fid,
                "n": f"Legacy {n}",
                "g": original,
                "p": f"+2010{n:08d}",
                "a": n % 2 == 0,
            },
        )

    await _run(db_session, m1.upgrade)

    rows = {
        r.id: r
        for r in (
            await db_session.execute(
                sa.text(
                    "SELECT f.id, f.name, f.wa_phone, f.active, f.response_rate,"
                    " f.avg_reply_min, f.version, v.code"
                    " FROM factories f LEFT JOIN vocabulary_values v"
                    " ON v.id = f.governorate_id"
                )
            )
        ).all()
    }
    assert len(rows) == len(LEGACY)  # every row preserved
    for n, (original, (code, _)) in enumerate(LEGACY.items()):
        row = rows[ids[original]]
        assert row.code == code, original
        # other data untouched
        assert (row.name, row.wa_phone, row.active) == (
            f"Legacy {n}",
            f"+2010{n:08d}",
            n % 2 == 0,
        )
        assert (row.response_rate, row.avg_reply_min, row.version) == (0.5, 12, 1)

    archive = {
        r.row_id: r
        for r in (
            await db_session.execute(
                sa.text(
                    "SELECT a.row_id, a.original_text, a.result, v.code"
                    " FROM catalog_legacy_values a LEFT JOIN vocabulary_values v"
                    " ON v.id = a.matched_value_id"
                    " WHERE a.source_table = 'factories'"
                    " AND a.source_column = 'governorate'"
                )
            )
        ).all()
    }
    assert set(archive) == set(ids.values())  # every value archived, once
    for original, (code, result) in LEGACY.items():
        entry = archive[ids[original]]
        assert entry.original_text == original  # verbatim, not normalized
        assert (entry.code, entry.result) == (code, result), original

    columns = await db_session.scalar(
        sa.text(
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_name = 'factories' AND column_name = 'governorate'"
        )
    )
    assert columns == 0


async def test_unmatched_values_appear_in_the_unmapped_report(
    db_session, client, actors
):
    existing = await db_session.scalar(sa.text("SELECT count(*) FROM factories"))
    if existing:
        pytest.skip("test DB holds committed factories; M1 downgrade would refuse")
    await _run(db_session, m1.downgrade)
    fid = uuid.uuid4()
    await db_session.execute(
        sa.text(
            "INSERT INTO factories (id, name, governorate, wa_phone, kind)"
            " VALUES (:i, 'Odd', 'Atlantis', '+201099999999', 'factory')"
        ),
        {"i": fid},
    )
    await _run(db_session, m1.upgrade)

    found = None
    after = None
    while found is None:
        params = {"limit": 100, **({"after": after} if after else {})}
        r = await client.get(
            "/v1/admin/vocabulary/unmapped",
            params=params,
            headers=actors.h("staff_viewer"),
        )
        assert r.status_code == 200, r.text
        found = next((i for i in r.json()["items"] if i["row_id"] == str(fid)), None)
        after = r.json()["next_cursor"]
        if not after:
            break
    assert found is not None
    assert found["original_text"] == "Atlantis"

    gov = await db_session.scalar(
        sa.text(
            "SELECT id FROM vocabulary_values WHERE list = 'governorate'"
            " AND code = 'giza'"
        )
    )
    mapped = await client.post(
        f"/v1/admin/vocabulary/unmapped/{found['id']}/map",
        json={"value_id": str(gov)},
        headers=actors.h("staff_owner"),
    )
    assert mapped.status_code == 204, mapped.text
    row = (
        await db_session.execute(
            sa.text("SELECT governorate_id, version FROM factories WHERE id = :i"),
            {"i": fid},
        )
    ).one()
    assert (row.governorate_id, row.version) == (gov, 2)
    events = (
        (
            await db_session.execute(
                sa.text("SELECT action FROM audit_events WHERE target_id IN (:a, :f)"),
                {"a": uuid.UUID(found["id"]), "f": fid},
            )
        )
        .scalars()
        .all()
    )
    assert sorted(events) == ["factory.profile_updated", "vocabulary.legacy_mapped"]


def _offline(fn) -> str:
    import io

    buffer = io.StringIO()
    ctx = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": buffer}
    )
    with Operations.context(ctx):
        fn()
    return buffer.getvalue()


def test_offline_upgrade_script_archives_before_dropping():
    """The offline (--sql) script runs the same set-based data step: the
    archive, the mapping and the archive guard all come before the drop."""
    sql = _offline(m1.upgrade)
    archive = sql.index("INSERT INTO catalog_legacy_values")
    apply = sql.index("UPDATE factories f SET governorate_id")
    guard = sql.index("not every governorate was archived")
    drop = sql.index("ALTER TABLE factories DROP COLUMN governorate")
    assert sql.index("CREATE TEMPORARY TABLE _m1_governorate") < archive
    assert archive < apply < guard < drop
    assert "similarity" not in sql and "levenshtein" not in sql  # never fuzzy


def test_offline_downgrade_script_carries_the_refusal_guard():
    sql = _offline(m1.downgrade)
    guard = sql.index("downgrade refused: factories exist")
    assert guard < sql.index("ADD COLUMN governorate")
