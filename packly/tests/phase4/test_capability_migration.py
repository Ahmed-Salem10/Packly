"""M2 (b3c9e5a1d7f2) on representative legacy data (plan 5.2), TEST DB.

As in the M1 test, the migration's own downgrade() and upgrade() run inside
the test's outer transaction, which is always rolled back, so the test DB
ends at head. Exact and alias matches, case and whitespace variants, Arabic
and English labels, misspellings (never fuzzy-matched), arrays mixing
matched and unmatched elements, duplicates, empty arrays and maximum-length
strings.
"""

import importlib.util
import io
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
    / "b3c9e5a1d7f2_capability_values.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("m2_for_test", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m2 = _load()

LONG = "x" * 60
# product_type, materials, printing -> expected
# (packaging code, product code, material codes, printing codes, needs_mapping)
CASES: list[tuple[str, list[str], list[str], tuple]] = [
    ("box", ["kraft"], ["offset"], ("box", None, {"kraft"}, {"offset"}, False)),
    (
        "  BOXES ",
        ["Kraft Paper"],
        ["FLEXO"],
        ("box", None, {"kraft"}, {"flexo"}, False),
    ),
    ("علب بيتزا", ["كرافت"], [], ("box", "pizza_box", {"kraft"}, set(), False)),
    ("Cups", [], ["silk screen"], ("cup", None, set(), {"screen"}, False)),
    ("Boxs", ["kraft"], [], (None, None, {"kraft"}, set(), True)),  # typo
    ("bag", ["kraft", "Kraftt", "pe"], [], ("bag", None, {"kraft", "pe"}, set(), True)),
    (
        "bag",
        ["kraft", "kraft"],
        ["offset", "Offset"],
        ("bag", None, {"kraft"}, {"offset"}, False),
    ),
    (LONG, [], [], (None, None, set(), set(), True)),
    ("", [], [], (None, None, set(), set(), True)),
]


async def _run(db_session, fn):
    conn = await db_session.connection()

    def go(sync_conn):
        with Operations.context(MigrationContext.configure(connection=sync_conn)):
            fn()

    await conn.run_sync(go)


async def _codes(db, cap_id, list_name) -> set[str]:
    rows = await db.execute(
        sa.text(
            "SELECT v.code FROM capability_values cv JOIN vocabulary_values v"
            " ON v.id = cv.value_id WHERE cv.capability_id = :c AND cv.list = :l"
        ),
        {"c": cap_id, "l": list_name},
    )
    return set(rows.scalars().all())


async def test_upgrade_maps_archives_and_flags_without_guessing(db_session):
    if await db_session.scalar(sa.text("SELECT count(*) FROM capabilities")):
        pytest.skip("test DB holds committed capabilities; M2 downgrade would refuse")
    await _run(db_session, m2.downgrade)

    fid = uuid.uuid4()
    await db_session.execute(
        sa.text(
            "INSERT INTO factories (id, name, wa_phone, kind)"
            " VALUES (:i, 'Legacy', '+201088888888', 'factory')"
        ),
        {"i": fid},
    )
    ids = []
    for n, (product_type, materials, printing, _) in enumerate(CASES):
        cid = uuid.uuid4()
        ids.append(cid)
        await db_session.execute(
            sa.text(
                "INSERT INTO capabilities (id, factory_id, product_type, summary,"
                " moq, lead_days, materials, printing)"
                " VALUES (:i, :f, :p, :s, :m, 3, :ma, :pr)"
            ),
            {
                "i": cid,
                "f": fid,
                "p": product_type,
                "s": f"summary {n}",
                "m": 100 + n,
                "ma": materials,
                "pr": printing,
            },
        )

    await _run(db_session, m2.upgrade)

    for n, (cid, (product_type, materials, printing, expected)) in enumerate(
        zip(ids, CASES, strict=True)
    ):
        packaging, product, mats, prints, flagged = expected
        row = (
            await db_session.execute(
                sa.text(
                    "SELECT pv.code AS packaging, tv.code AS product, c.summary,"
                    " c.moq, c.needs_mapping, c.moq_unit, c.lead_time_unit,"
                    " c.version FROM capabilities c"
                    " LEFT JOIN vocabulary_values pv ON pv.id = c.packaging_type_id"
                    " LEFT JOIN vocabulary_values tv ON tv.id = c.product_type_id"
                    " WHERE c.id = :i"
                ),
                {"i": cid},
            )
        ).one()
        assert (row.packaging, row.product) == (packaging, product), product_type
        assert row.needs_mapping is flagged, product_type
        assert (row.summary, row.moq) == (f"summary {n}", 100 + n)  # untouched
        assert (row.moq_unit, row.lead_time_unit, row.version) == ("piece", "day", 1)
        assert await _codes(db_session, cid, "material") == mats
        assert await _codes(db_session, cid, "printing_method") == prints

        archive = (
            await db_session.execute(
                sa.text(
                    "SELECT source_column, original_text, result"
                    " FROM catalog_legacy_values WHERE row_id = :i"
                    " AND source_table = 'capabilities'"
                    " ORDER BY source_column, migrated_at, original_text"
                ),
                {"i": cid},
            )
        ).all()
        # Every original element archived verbatim, duplicates included.
        by_column: dict[str, list[str]] = {}
        for entry in archive:
            by_column.setdefault(entry.source_column, []).append(entry.original_text)
        assert by_column.get("product_type") == [product_type]
        assert sorted(by_column.get("materials", [])) == sorted(materials)
        assert sorted(by_column.get("printing", [])) == sorted(printing)
        unmatched = [e for e in archive if e.result == "unmatched"]
        assert bool(unmatched) is flagged

    for column in ("product_type", "materials", "printing"):
        assert not await db_session.scalar(
            sa.text(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'capabilities' AND column_name = :c"
            ),
            {"c": column},
        )


async def test_downgrade_is_refused_once_a_capability_exists(db_session):
    if await db_session.scalar(sa.text("SELECT count(*) FROM capabilities")):
        pytest.skip("test DB holds committed capabilities")
    fid = uuid.uuid4()
    await db_session.execute(
        sa.text(
            "INSERT INTO factories (id, name, wa_phone, kind)"
            " VALUES (:i, 'Any', '+201077777777', 'factory')"
        ),
        {"i": fid},
    )
    await db_session.execute(
        sa.text(
            "INSERT INTO capabilities (id, factory_id, summary, moq, lead_days)"
            " VALUES (:i, :f, 's', 1, 1)"
        ),
        {"i": uuid.uuid4(), "f": fid},
    )
    with pytest.raises(m2.MigrationBlockedError):
        await _run(db_session, m2.downgrade)


async def test_database_refuses_inconsistent_rows(db_session):
    """Typed references and CHECKs hold against direct SQL (T-13)."""
    fid = uuid.uuid4()
    await db_session.execute(
        sa.text(
            "INSERT INTO factories (id, name, wa_phone, kind)"
            " VALUES (:i, 'Direct', '+201066666666', 'factory')"
        ),
        {"i": fid},
    )
    ids = dict(
        (
            await db_session.execute(
                sa.text("SELECT list || ':' || code, id FROM vocabulary_values")
            )
        ).all()
    )
    attempts = [
        # a material in the packaging-type slot
        ("packaging_type_id = :v", {"v": ids["material:kraft"]}),
        # a product type of another packaging type
        (
            "packaging_type_id = :p, product_type_id = :v",
            {"p": ids["packaging_type:bag"], "v": ids["product_type:pizza_box"]},
        ),
        ("product_type_id = :v", {"v": ids["product_type:pizza_box"]}),
        ("lead_time_unit = 'week', lead_days = 10", {}),
        ("size_min_mm = 50, size_max_mm = 10", {}),
        ("moq_unit = 'barrel'", {}),
        ("offering = 'rental'", {}),
    ]
    for assignment, params in attempts:
        cid = uuid.uuid4()
        async with db_session.begin_nested():
            await db_session.execute(
                sa.text(
                    "INSERT INTO capabilities (id, factory_id, summary, moq, lead_days)"
                    " VALUES (:i, :f, 's', 1, 7)"
                ),
                {"i": cid, "f": fid},
            )
        with pytest.raises(sa.exc.IntegrityError):
            async with db_session.begin_nested():
                await db_session.execute(
                    sa.text(f"UPDATE capabilities SET {assignment} WHERE id = :i"),
                    {"i": cid, **params},
                )
    cid = uuid.uuid4()
    async with db_session.begin_nested():
        await db_session.execute(
            sa.text(
                "INSERT INTO capabilities (id, factory_id, summary, moq, lead_days)"
                " VALUES (:i, :f, 's', 1, 7)"
            ),
            {"i": cid, "f": fid},
        )
    with pytest.raises(sa.exc.IntegrityError):  # a printing method as a material
        async with db_session.begin_nested():
            await db_session.execute(
                sa.text(
                    "INSERT INTO capability_values (capability_id, value_id, list)"
                    " VALUES (:c, :v, 'material')"
                ),
                {"c": cid, "v": ids["printing_method:flexo"]},
            )


def _offline(fn) -> str:
    buffer = io.StringIO()
    ctx = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": buffer}
    )
    with Operations.context(ctx):
        fn()
    return buffer.getvalue()


def test_offline_upgrade_archives_before_dropping_and_never_fuzzy():
    sql = _offline(m2.upgrade)
    archive = sql.index("INSERT INTO catalog_legacy_values")
    guard = sql.index("not every printing value was archived")
    drop = sql.index("ALTER TABLE capabilities DROP COLUMN printing")
    assert sql.index("CREATE TEMPORARY TABLE _m2_product") < archive < guard < drop
    assert "similarity" not in sql and "levenshtein" not in sql


def test_offline_downgrade_carries_the_refusal_guard():
    sql = _offline(m2.downgrade)
    assert sql.index("downgrade refused: capabilities exist") < sql.index(
        "ADD COLUMN product_type"
    )
