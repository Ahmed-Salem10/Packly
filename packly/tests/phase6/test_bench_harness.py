"""Phase 6A.7: the benchmark harness without the benchmark container.

The guard refuses every database but the O-8b one; the statistics are the
protocol's (order statistics, distribution-free p95 interval, "meets" =
interval upper end within target); the EXPLAIN statement compiles and runs;
and (``e2e_db``, on the disposable ``packly_e2e``) one small measured cell
runs end to end: log pairing, refusals at 2L, artifacts. Nothing here is a
timing result.
"""

import json
import random
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from packly.modules.sourcing.matching import service
from tools.bench import suggestions_bench as bench
from tools.bench import writer
from tools.bench.generator import Params, build
from tools.eval.stats import quantile_ci_ranks

GOOD = "postgresql+asyncpg://bench:pw@127.0.0.1:5436/packly_bench"


@pytest.mark.parametrize(
    "url",
    [
        "",
        "postgresql+asyncpg://bench:pw@127.0.0.1:5435/packly_bench",  # the test server
        "postgresql+asyncpg://bench:pw@127.0.0.1:5433/packly_bench",  # the dev server
        "postgresql+asyncpg://bench:pw@127.0.0.1:5436/packly_p5_test",
        "postgresql+asyncpg://bench:pw@localhost:5436/packly_bench",
        "mysql://bench:pw@127.0.0.1:5436/packly_bench",
    ],
)
def test_the_guard_refuses_every_other_database(monkeypatch, url):
    monkeypatch.setenv(bench.URL_VARIABLE, url)
    with pytest.raises(bench.Refused):
        bench.bench_url()


def test_the_guard_accepts_only_the_benchmark_database(monkeypatch):
    monkeypatch.setenv(bench.URL_VARIABLE, GOOD)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv(
        "TEST_DATABASE_URL", "postgresql+asyncpg://t:pw@127.0.0.1:5435/packly_p5_test"
    )
    assert bench.bench_url() == GOOD
    monkeypatch.setenv("DATABASE_URL", GOOD)  # the same server as the app's
    with pytest.raises(bench.Refused, match="equals DATABASE_URL"):
        bench.bench_url()


def test_artifacts_and_state_stay_outside_the_repository(tmp_path):
    with pytest.raises(bench.Refused):
        bench._out(str(bench.PROJECT / "bench-out"))
    with pytest.raises(bench.Refused):
        bench._state(str(bench.PROJECT.parent / "docs" / "state.json"))
    assert bench._out(str(tmp_path / "out")).is_dir()


def _samples(values, outcome="ok"):
    return [{"outcome": outcome, "server_ms": v, "client_ms": v + 1.0} for v in values]


def test_statistics_are_order_statistics_with_a_distribution_free_interval():
    values = [float(v) for v in range(1, 501)]
    random.Random(1).shuffle(values)
    cell = {"listed": 1000, "rfq_cell": "items5", "concurrency": 1, "worst": False}
    s = bench.summarize(cell, _samples(values))
    assert s["n"] == 500
    assert s["server_ms"]["p50"] == 250.0
    assert s["server_ms"]["p95"] == 475.0
    assert s["server_ms"]["p99"] == 495.0
    low, high, coverage = quantile_ci_ranks(500, bench.Fraction(95, 100))
    assert (s["server_ms"]["p95_ci"]["low"], s["server_ms"]["p95_ci"]["high"]) == (
        float(low),
        float(high),
    )
    # Exact binomial ranks for n = 500 (plan v2 4.1: "roughly 466th to 485th").
    assert (low, high) == (465, 485) and coverage >= 0.95
    assert s["target_ms"] == 300.0 and s["meets"] is False  # the upper end is ~485 ms
    fast = bench.summarize(cell, _samples([v / 2 for v in values]))
    assert fast["meets"] is True  # upper end ~242 ms ≤ 300 ms


def test_targets_apply_only_warm_at_concurrency_one_and_the_worst_case_is_a_flag():
    values = [float(v) for v in range(1, 501)]
    concurrent = bench.summarize(
        {"listed": 1000, "rfq_cell": "items5", "concurrency": 2, "worst": False},
        _samples(values),
    )
    assert "meets" not in concurrent
    unknown = bench.summarize(
        {"listed": 100, "rfq_cell": "items5", "concurrency": 1, "worst": False},
        _samples(values),
    )
    assert "meets" not in unknown  # no target at 100
    worst = {"listed": 10000, "rfq_cell": "worst50", "concurrency": 1, "worst": True}
    assert (
        bench.summarize(worst, _samples(values))["worst_case_never_times_out"] is True
    )
    timed_out = _samples(values) + [
        {"outcome": "suggestions_unavailable", "server_ms": None, "client_ms": 2001.0}
    ]
    assert bench.summarize(worst, timed_out)["worst_case_never_times_out"] is False
    assert (
        bench.summarize(worst, _samples([*values[:-1], 2000.0]))[
            "worst_case_never_times_out"
        ]
        is False
    )


async def test_the_explain_statement_compiles_and_runs(db_session: AsyncSession):
    data = build(Params(listed=30, rfq_pool=1))
    await writer.write(db_session, data)
    rfq = data.rfqs["items5"][0]
    sql = bench.explain_sql(rfq, data.buyer_org_id, service.MAX_LIMIT)
    plan = await db_session.scalar(
        sa.text("EXPLAIN (ANALYZE, BUFFERS, TIMING, FORMAT JSON) " + sql)
    )
    assert plan[0]["Plan"]["Node Type"]
    assert "Execution Time" in plan[0]


@pytest.mark.e2e_db
async def test_one_small_cell_runs_end_to_end(tmp_path):
    from tests.test_e2e_lifecycle import E2E_URL, _prepare

    prepared = _prepare()
    assert prepared.returncode == 0, prepared.stderr
    data = build(Params(listed=60, rfq_pool=6))
    seed_engine = create_async_engine(E2E_URL, poolclass=NullPool)
    async with AsyncSession(seed_engine) as db:
        await writer.write(db, data)
        await db.commit()
    await seed_engine.dispose()

    original = service.require_quota
    rig = await bench.make_rig(
        E2E_URL,
        {
            "buyer_user_id": str(data.buyer_user_id),
            "buyer_org_id": str(data.buyer_org_id),
        },
    )
    try:
        assert service.require_quota is not original  # stubbed: no Redis
        pool = data.rfqs["items5"]
        rng = random.Random(6001)
        cells = {}
        for c in (1, 4):
            cell = {
                "listed": 60,
                "rfq_cell": "items5",
                "concurrency": c,
                "worst": False,
            }
            cells[c] = await bench.measure(
                rig, cell, pool, n=24, warmup=4, rng=rng, out=tmp_path, stamp="test"
            )
    finally:
        service.require_quota = original
        await rig.engine.dispose()
    one = cells[1]
    assert one["outcomes"] == {"ok": 24} and one["n"] == 24
    assert 0 < one["server_ms"]["p50"] <= one["client_ms"]["p50"]
    four = cells[4]
    assert (
        four["refused_share"] == 0.5 and four["about_half_refused"]
    )  # 2 of 4 each time
    lines = (tmp_path / "bench-test.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 48
    first = json.loads(lines[0])
    assert first["cell"] == "listed60-items5-c1" and first["server_ms"] > 0
    assert uuid.UUID(first["rfq_id"]) in pool
    explains = sorted((tmp_path / "explain").glob("listed60-items5-c1-*.json"))
    assert len(explains) == 6  # min(20, pool)
    assert service.SLOTS.in_use == 0
