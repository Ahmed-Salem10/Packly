"""Phase 6A.7: the benchmark generator is deterministic, has the protocol's
distributions (plan v2 4.1) and writes data the schema accepts and the
matcher evaluates exactly like the oracle. No timing here."""

import hashlib
import statistics
from collections import Counter

from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.sourcing.matching import adapter, query, rules
from tests.phase6.test_matching_sql import read_world
from tools.bench import generator, writer
from tools.bench.generator import Params, build


def _digest(data: generator.Data) -> str:
    return hashlib.sha256(repr(sorted(data.rows.items())).encode()).hexdigest()


def test_the_same_seed_gives_the_same_rows_and_another_seed_does_not():
    small = Params(listed=60, rfq_pool=3)
    assert _digest(build(small)) == _digest(build(small))
    assert _digest(build(small)) != _digest(
        build(Params(listed=60, rfq_pool=3, seed=6002))
    )
    assert Params().seed == 6001
    assert Params().header()["seed"] == 6001


def test_the_distributions_follow_the_protocol():
    p = Params(listed=2000, rfq_pool=5)
    data = build(p)
    factories = data.rows["factories"]
    assert len(factories) == 2000 + 400  # 20% noise on top
    listed = factories[:2000]
    caps = Counter(c["factory_id"] for c in data.rows["capabilities"])
    per_listed = [caps[f["id"]] for f in listed]
    assert max(per_listed) == 200
    assert per_listed.count(200) == 20  # exactly 1%
    ordinary = [n for n in per_listed if n != 200]
    assert 4.5 < statistics.mean(ordinary) < 5.5  # 1 + Geometric(mean 4)
    assert min(per_listed) >= 1

    rows = data.rows["capabilities"]
    with_pkg = [c for c in rows if c["packaging_type_id"] is not None]
    blank = sum(c["product_type_id"] is None for c in with_pkg) / len(with_pkg)
    assert 0.28 < blank < 0.32
    assert 0.09 < sum(c["offering"] == "service" for c in rows) / len(rows) < 0.11
    assert 0.015 < sum(c["needs_mapping"] for c in rows) / len(rows) < 0.025
    legacy = len(data.rows["catalog_legacy_values"]) / len(rows)
    assert 0.19 < legacy < 0.21
    units = Counter(c["moq_unit"] for c in rows)
    assert 0.68 < units["piece"] / len(rows) < 0.72
    assert all(10 <= c["moq"] <= 100_000 for c in rows)

    coverage_all = sum(f["coverage_all"] for f in factories) / len(factories)
    assert 0.13 < coverage_all < 0.17
    with_extra = {v["factory_id"] for v in data.rows.get("factory_values", [])}
    assert 0.23 < len(with_extra) / len(factories) < 0.27

    hottest = Counter(c["packaging_type_id"] for c in with_pkg).most_common(1)[0][0]
    assert hottest == data.hottest_packaging  # Zipf rank 1
    assert set(data.rfqs) == {"items1", "items5", "items20", "items50"}
    assert all(len(ids) == 5 for ids in data.rfqs.values())


def test_the_worst_case_covers_everything_on_the_hottest_packaging():
    data = build(Params(listed=50, rfq_pool=2, worst=True))
    assert all(f["coverage_all"] for f in data.rows["factories"])
    assert set(data.rfqs) == {"worst50"}
    items = data.rows["rfq_items"]
    assert len(items) == 2 * 50
    assert {i["packaging_type_id"] for i in items} == {data.hottest_packaging}


async def test_the_written_data_matches_the_oracle(db_session: AsyncSession):
    data = build(Params(listed=40, rfq_pool=2))
    await writer.write(db_session, data)
    checked = 0
    suggested = 0
    for ids in data.rfqs.values():
        rfq_id = ids[0]
        oracle_rfq, factories = await read_world(db_session, rfq_id, data.buyer_org_id)
        want = rules.suggest(oracle_rfq, factories, limit=30)
        rows = (
            await db_session.execute(
                query.suggestions(rfq_id, data.buyer_org_id, limit=30)
            )
        ).mappings()
        assert adapter.to_evaluations(rows) == want, rfq_id
        checked += 1
        suggested += len(want)
    assert checked == 4
    assert suggested > 0  # the data produces suggestions at all
