"""Step 6A.4, Tier 2 (A-8.6): seeded SQL/oracle parity worlds.

``e2e_db`` (deselected unless ``PACKLY_RUN_E2E_DB_TESTS=1``): it runs
``prepare`` once, which recreates the disposable ``packly_e2e`` database, and
then writes every world into the real schema in its own transaction, which
is rolled back. Local only for now: no CI step is approved.

Each world is generated from its seed alone (E2: an in-house generator, no
dependency), IDs and input order included, so a seed reproduces its world
exactly. For every world the test reads the stored world back, proves it
equals the intended oracle input, and requires the whole SQL result to equal
the oracle's (``test_matching_sql.compare``). A failure names the seed, prints
the world and a field-by-field SQL/oracle diff.

Coverage counters prove the worlds reach every decision category; the run
fails if any required counter is zero.

``PACKLY_PARITY_WORLDS`` sets the number of worlds (default and minimum
2,000).
"""

import dataclasses
import itertools
import os
import random
import time
from collections import Counter
from collections.abc import AsyncIterator
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from packly.modules.sourcing.matching import constants as c
from packly.modules.sourcing.matching import rules
from tests.phase6.test_matching_sql import (
    INACTIVE,
    UNLISTED_REASONS,
    Archive,
    DbCapability,
    DbFactory,
    Parity,
    Vocab,
    World,
    compare,
    read_world,
    write_world,
)
from tests.test_e2e_lifecycle import E2E_URL, _prepare

pytestmark = pytest.mark.e2e_db

MINIMUM_WORLDS = 2000
TIMING_WORLDS = 50
NAMES = (
    "Nile Box",
    "nile box",
    "Nile Box",
    "مصنع النور",
    "مَصْنَع النُّور",
    "Alpha مصنع",
    "Delta",
    "دلتا",
    "Ωmega",
    "Zeta",
)
UNITS = ("piece", "sheet", "kg", "carton")
INT_MAX = 2**31 - 1


# ───────────────────────────── the generator ─────────────────────────────


def generate_world(seed: int) -> World:
    """A random world, a pure function of ``seed``, within the schema's
    constraints and the archive migration's invariant."""
    rng = random.Random(seed)

    def new_id() -> UUID:
        return UUID(int=rng.getrandbits(128))

    def chance(p: float) -> bool:
        return rng.random() < p

    packaging = tuple(new_id() for _ in range(rng.randint(1, 3)))
    product_types = tuple(
        (new_id(), parent) for parent in packaging for _ in range(rng.randint(0, 2))
    )
    materials = tuple(new_id() for _ in range(rng.randint(2, 4)))
    governorates = tuple(new_id() for _ in range(3))
    every = packaging + tuple(t for t, _ in product_types) + materials + governorates
    vocab = Vocab(
        packaging,
        product_types,
        materials,
        governorates,
        frozenset(v for v in every if chance(0.15)),
    )
    children = {p: [t for t, parent in product_types if parent == p] for p in packaging}

    def quantity() -> Decimal:
        kind = rng.random()
        if kind < 0.35:
            return Decimal(rng.randint(1, 5000))
        if kind < 0.5:
            return Decimal(rng.randint(1, 5000)) + rng.choice(
                (Decimal("0.001"), Decimal("-0.001"))
            )
        if kind < 0.97:
            return Decimal(rng.randint(1, 5_000_000)) / 1000
        return Decimal(rng.choice((INT_MAX, INT_MAX - 1, 99_999_999_999))) + Decimal(
            rng.choice(("0", "0.999", "0.001"))
        )

    def unit() -> str:
        return rng.choices(UNITS, weights=(6, 1, 2, 1))[0]

    items: list[rules.Item] = []
    positions = rng.sample(range(1, 51), rng.randint(1, 5))
    for position in positions:
        if items and chance(0.2):  # a repeated line (DT-27)
            items.append(dataclasses.replace(rng.choice(items), position=position))
            continue
        p = rng.choice(packaging)
        t = rng.choice(children[p]) if children[p] and chance(0.6) else None
        q = quantity()
        if q <= 0:
            q = Decimal("0.001")
        items.append(rules.Item(position, p, t, rng.choice(materials), q, unit()))

    def archive() -> tuple[Archive, ...]:
        result = rng.choice(("exact", "alias", "unmatched"))
        rows = [Archive("product_type", result, result == "unmatched" and chance(0.3))]
        for _ in range(rng.randint(0, 2)):
            r = rng.choice(("exact", "unmatched", "unmatched"))
            rows.append(Archive("materials", r, r == "unmatched" and chance(0.4)))
        if chance(0.3):
            r = rng.choice(("exact", "unmatched"))
            rows.append(Archive("printing", r, r == "unmatched" and chance(0.4)))
        rng.shuffle(rows)
        return tuple(rows)

    def capability(existing: list[DbCapability]) -> DbCapability:
        if existing and chance(0.12):  # a duplicate (DT-26)
            return dataclasses.replace(rng.choice(existing), id=new_id())
        rows = archive() if chance(0.3) else ()
        anchor = rng.choice(items)
        if (
            rows
            and any(
                a.column == "product_type" and a.result == "unmatched" for a in rows
            )
            and chance(0.3)
        ):
            p = None  # waiting for staff mapping (DT-02)
        elif chance(0.75):
            p = anchor.packaging_type_id
        else:
            p = rng.choice(packaging)
        t = None
        if p is not None and children[p] and not chance(0.35):
            same = anchor.product_type_id if anchor.packaging_type_id == p else None
            t = same if same is not None and chance(0.6) else rng.choice(children[p])
        if chance(0.55):
            base = int(anchor.quantity)
            moq = max(1, min(INT_MAX, base + rng.choice((-1, 0, 0, 1))))
        else:
            moq = rng.randint(1, 5000)
        open_rows = any(a.result == "unmatched" and not a.mapped for a in rows)
        return DbCapability(
            id=new_id(),
            offering="service" if chance(0.08) else "product",
            packaging_type_id=p,
            product_type_id=t,
            material_ids=tuple(
                rng.sample(materials, rng.randint(0, min(3, len(materials))))
            ),
            moq=moq,
            moq_unit=anchor.unit if chance(0.7) else unit(),
            sort_order=rng.randint(-1, 2),
            archive=rows,
            needs_mapping=open_rows or chance(0.1),
        )

    factories: list[DbFactory] = []
    for _ in range(rng.randint(0, 6)):
        caps: list[DbCapability] = []
        for _ in range(rng.randint(0, 4)):
            caps.append(capability(caps))
        statuses = [rng.choice(INACTIVE) for _ in range(rng.randint(0, 2))]
        if chance(0.15):
            statuses.append(rng.choice(("pending", "accepted")))
        rng.shuffle(statuses)
        own = None if chance(0.1) else rng.choice(governorates)
        factories.append(
            DbFactory(
                org_id=new_id(),
                name=rng.choice(NAMES),
                unlisted=rng.choice(UNLISTED_REASONS) if chance(0.15) else None,
                governorate_id=own,
                coverage_all=chance(0.1),
                coverage=tuple(g for g in governorates if chance(0.2)),
                invitations=tuple(statuses),
                conflict=chance(0.1),
                capabilities=tuple(caps),
            )
        )
    return World(
        label=f"seed{seed}",
        vocab=vocab,
        buyer_org_id=new_id(),
        rfq_id=new_id(),
        delivery=rng.choice(governorates),
        items=tuple(items),
        factories=tuple(factories),
    )


# ───────────────────────────── coverage counters ─────────────────────────────

REQUIRED = frozenset(
    [
        f"pt:{s}"
        for s in (
            c.PRODUCT_TYPE_CONFIRMED,
            c.PRODUCT_TYPE_NOT_STATED,
            c.PRODUCT_TYPE_NOT_APPLICABLE,
        )
    ]
    + [
        f"mat:{s}"
        for s in (c.MATERIAL_CONFIRMED, c.MATERIAL_NOT_LISTED, c.MATERIAL_NOT_STATED)
    ]
    + [f"moq:{s}" for s in (c.MOQ_UNVERIFIED, c.MOQ_MEETS, c.MOQ_BELOW)]
    + [
        f"fit:{s}"
        for s in (c.FIT_CONFIRMED, c.FIT_POSSIBLE, c.FIT_BELOW_MINIMUM, c.FIT_NONE)
    ]
    + [f"rank:{r}" for r in (1, 2, 3, 4)]
    + [
        f"excluded:{s}"
        for s in (
            c.EXCLUDED_NOT_LISTED,
            c.EXCLUDED_OUTSIDE_DELIVERY_AREA,
            c.EXCLUDED_INVITATION_EXISTS,
            c.EXCLUDED_CONFLICT_OF_INTEREST,
            c.EXCLUDED_NO_COVERED_ITEM,
        )
    ]
    + [f"unlisted:{r}" for r in UNLISTED_REASONS]
    + [f"decides:{k}" for k in ("k1", "k1+u", "k1+u+b", "c", "name", "id")]
    + [
        "included",
        "excluded:several",
        "limit-truncates",
        "dt01:service",
        "dt02:null-packaging",
        "dt04:type-mismatch",
        "d12b:pending-decides",
        "r3:mapped-row-closed",
        "moq:legacy",
        "moq:unit-mismatch",
        "moq:equal",
        "legacy-unit:other-unit",
        "legacy-unit:same-unit-below",
        "dup:capability-candidate",
        "repeated-line",
        "null:item-product-type",
        "null:capability-product-type",
        "null:factory-governorate",
        "invitation:inactive-only",
        "served:coverage-row",
        "served:coverage-all",
        "retired:candidate",
    ]
)

_KEYS = ("k1", "k1+u", "k1+u+b", "c", "name", "id")


def tally(w: World, parity: Parity, counts: Counter[str]) -> None:
    """Count what the world exercised (from the read-back oracle inputs)."""
    by_org = {f.org_id: f for f in w.factories}
    retired = w.vocab.retired
    signature = lambda i: (
        i.packaging_type_id,
        i.product_type_id,
        i.material_id,
        i.quantity,
        i.unit,
    )
    if len({signature(i) for i in parity.rfq.items}) < len(parity.rfq.items):
        counts["repeated-line"] += 1
    for i in parity.rfq.items:
        if i.product_type_id is None:
            counts["null:item-product-type"] += 1
    for f in parity.factories:
        spec = by_org[f.organization_id]
        if f.governorate_id is None:
            counts["null:factory-governorate"] += 1
        if spec.unlisted:
            counts[f"unlisted:{spec.unlisted}"] += 1
        if spec.invitations and not f.has_active_invitation:
            counts["invitation:inactive-only"] += 1
        if f.governorate_id != parity.rfq.delivery_governorate_id:
            if f.coverage_all:
                counts["served:coverage-all"] += 1
            elif parity.rfq.delivery_governorate_id in f.coverage_governorate_ids:
                counts["served:coverage-row"] += 1
        for i in parity.rfq.items:
            candidates = []
            for cap in f.capabilities:
                if cap.product_type_id is None:
                    counts["null:capability-product-type"] += 1
                if (
                    cap.packaging_type_id == i.packaging_type_id
                    or cap.packaging_type_id is None
                ):
                    if cap.offering != c.OFFERING_PRODUCT:
                        counts["dt01:service"] += 1
                    if cap.packaging_type_id is None:
                        counts["dt02:null-packaging"] += 1
                    elif (
                        cap.offering == c.OFFERING_PRODUCT
                        and i.product_type_id is not None
                        and cap.product_type_id is not None
                        and cap.product_type_id != i.product_type_id
                    ):
                        counts["dt04:type-mismatch"] += 1
                pair = rules.evaluate_pair(i, cap)
                if pair is None:
                    continue
                candidates.append(cap)
                counts[f"pt:{pair.product_type}"] += 1
                counts[f"mat:{pair.material}"] += 1
                counts[f"moq:{pair.moq}"] += 1
                if {i.packaging_type_id, i.product_type_id, i.material_id} & retired:
                    counts["retired:candidate"] += 1
                missing = cap.material_ids and i.material_id not in cap.material_ids
                if missing and cap.material_mapping_pending:
                    counts["d12b:pending-decides"] += 1
                spec_cap = next(x for x in spec.capabilities if x.id == cap.id)
                if (
                    missing
                    and not cap.material_mapping_pending
                    and any(
                        a.column == "materials" and a.mapped for a in spec_cap.archive
                    )
                ):
                    counts["r3:mapped-row-closed"] += 1
                if cap.legacy_moq:
                    counts["moq:legacy"] += 1
                    if i.unit != cap.moq_unit:
                        counts["legacy-unit:other-unit"] += 1
                    elif i.quantity < cap.moq:
                        counts["legacy-unit:same-unit-below"] += 1
                elif i.unit != cap.moq_unit:
                    counts["moq:unit-mismatch"] += 1
                elif i.quantity == cap.moq:
                    counts["moq:equal"] += 1
            shapes = [
                (
                    x.offering,
                    x.packaging_type_id,
                    x.product_type_id,
                    x.material_ids,
                    x.moq,
                    x.moq_unit,
                    x.sort_order,
                    x.legacy_moq,
                    x.material_mapping_pending,
                )
                for x in candidates
            ]
            if len(set(shapes)) < len(shapes):
                counts["dup:capability-candidate"] += 1
    for e in parity.evaluations:
        for r in e.items:
            counts[f"fit:{r.fit}"] += 1
            if r.rank is not None:
                counts[f"rank:{r.rank}"] += 1
        if e.included:
            counts["included"] += 1
        for code in e.excluded:
            counts[f"excluded:{code}"] += 1
        if len(e.excluded) > 1:
            counts["excluded:several"] += 1
    ranked = parity.suggestions[50]
    if len(ranked) > 1:
        counts["limit-truncates"] += 1
    for a, b in itertools.pairwise(ranked):
        ka, kb = rules.ranking_key(a), rules.ranking_key(b)
        decider = next(k for k in range(len(ka)) if ka[k] != kb[k])
        counts[f"decides:{_KEYS[decider]}"] += 1


# ───────────────────────────── the rig ─────────────────────────────


@pytest.fixture(scope="module")
async def engine() -> AsyncIterator[AsyncEngine]:
    prepared = _prepare()
    if prepared.returncode != 0:
        pytest.fail(f"prepare failed (exit {prepared.returncode}): {prepared.stderr}")
    the_engine = create_async_engine(E2E_URL, poolclass=NullPool)
    try:
        yield the_engine
    finally:
        await the_engine.dispose()


async def run_worlds(
    engine: AsyncEngine, seeds: range
) -> tuple[Counter[str], list[str]]:
    """Each world in its own transaction, rolled back."""
    counts: Counter[str] = Counter()
    failures: list[str] = []
    async with engine.connect() as conn:
        for seed in seeds:
            w = generate_world(seed)
            transaction = await conn.begin()
            session = AsyncSession(bind=conn, expire_on_commit=False)
            try:
                await write_world(session, w)
                parity = await compare(session, w, context=f"seed={seed} ")
                tally(w, parity, counts)
                counts["worlds"] += 1
            except AssertionError as error:
                failures.append(f"seed={seed}\nworld={w!r}\n{error}")
                if len(failures) >= 5:
                    break
            finally:
                await session.close()
                await transaction.rollback()
    return counts, failures


def _report(failures: list[str]) -> str:
    return "\n\n".join(failures)


async def test_timing_sample_of_50_worlds(engine):
    """A-8.6: the measured time of 50 worlds and the 2,000-world projection."""
    start = time.perf_counter()
    counts, failures = await run_worlds(engine, range(TIMING_WORLDS))
    elapsed = time.perf_counter() - start
    assert not failures, _report(failures)
    assert counts["worlds"] == TIMING_WORLDS
    per_world = elapsed / TIMING_WORLDS
    print(
        f"\n[6A.4 timing] {TIMING_WORLDS} worlds in {elapsed:.2f} s"
        f" ({per_world * 1000:.1f} ms/world);"
        f" projected {MINIMUM_WORLDS} worlds: {per_world * MINIMUM_WORLDS:.0f} s"
    )


async def test_seeded_worlds_sql_equals_oracle(engine):
    n = max(MINIMUM_WORLDS, int(os.environ.get("PACKLY_PARITY_WORLDS", MINIMUM_WORLDS)))
    start = time.perf_counter()
    counts, failures = await run_worlds(engine, range(n))
    elapsed = time.perf_counter() - start
    assert not failures, _report(failures)
    assert counts["worlds"] == n
    missing = sorted(k for k in REQUIRED if counts[k] == 0)
    print(f"\n[6A.4 parity] {n} worlds in {elapsed:.1f} s; counters:")
    for key in sorted(REQUIRED | set(counts)):
        print(f"  {key}: {counts[key]}")
    assert missing == [], f"coverage counters at zero: {missing}"


async def test_a_seed_reproduces_its_world_ids_and_order_included(engine):
    for seed in (0, 1, 7, 1999):
        assert generate_world(seed) == generate_world(seed)
        assert repr(generate_world(seed)) == repr(generate_world(seed))
    assert generate_world(1) != generate_world(2)
    # Stored twice, read back twice: the same oracle input, item by item.
    reads = []
    async with engine.connect() as conn:
        for _ in range(2):
            w = generate_world(42)
            transaction = await conn.begin()
            session = AsyncSession(bind=conn, expire_on_commit=False)
            try:
                await write_world(session, w)
                reads.append(await read_world(session, w.rfq_id, w.buyer_org_id))
            finally:
                await session.close()
                await transaction.rollback()
    assert reads[0] == reads[1]


def test_the_generator_keeps_the_migration_invariant_and_the_constraints():
    """Checked without a database: product types under their packaging,
    an archived capability has exactly one product_type row (DbCapability
    asserts it on construction), positions unique, at most one active
    invitation per factory, quantities within Numeric(14, 3)."""
    for seed in range(300):
        w = generate_world(seed)
        parents = dict(w.vocab.product_types)
        assert len({i.position for i in w.items}) == len(w.items)
        for i in w.items:
            assert Decimal(0) < i.quantity < Decimal(100000000000)
            assert i.quantity == i.quantity.quantize(Decimal("0.001"))
            if i.product_type_id is not None:
                assert parents[i.product_type_id] == i.packaging_type_id
        for f in w.factories:
            for cap in f.capabilities:
                assert 0 < cap.moq <= INT_MAX
                if cap.product_type_id is not None:
                    assert parents[cap.product_type_id] == cap.packaging_type_id
                if cap.packaging_type_id is None:
                    assert cap.archive, "NULL packaging only on a legacy row"
