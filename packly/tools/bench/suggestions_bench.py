"""Suggestions benchmark (Phase 6A.7; plan v2 4.1, decision E8, A-9.13).

Manual, never in CI. Runs only against the isolated benchmark database of
O-8b (a dedicated local container; its exact name, port, volume and limits
need the founder's approval before it exists). Results are evidence for
G-Perf on that host only, **never** a statement of production capacity.

    uv run python -m tools.bench.suggestions_bench env   --out DIR
    uv run python -m tools.bench.suggestions_bench seed  --listed 1000 [--worst] [--seed 6001]
    uv run python -m tools.bench.suggestions_bench run   --out DIR [--items 1 5 20 50]
                                                         [--concurrency 1 2 4] [--n 500]
    uv run python -m tools.bench.suggestions_bench cold  --out DIR

``PACKLY_BENCH_DATABASE_URL`` names the database. The harness refuses any
URL but ``127.0.0.1:5436/packly_bench`` (the proposed O-8b names; change
``BENCH_*`` only with the approved ones). It never reads ``.env``: it
works from a temporary directory and sets every setting it needs to a
non-secret placeholder. Redis is not used: the quota check is replaced by
a no-op (recorded in the header), so server time is the slot, the snapshot
transaction, the matcher and the entries.

Measurement (plan v2 4.1): server-side latency is ``duration_ms`` from the
service's own ``factory_suggestions`` log event (slot admission to response
build); client latency adds the session, the pool checkout and JSON
serialization (there is no HTTP layer). Warm cells: 50 warm-up requests,
then ``n`` measured, RFQs drawn by seed from a pool of 50. At concurrency
2L about half the requests must be refused (checked, not timed). Cold: the
operator restarts the benchmark container, then one request for each of 30
RFQs; reported without a target. ``EXPLAIN (ANALYZE, BUFFERS, TIMING,
FORMAT JSON)`` on 20 sampled requests per cell, for diagnosis only.

Statistics: p50, p95 and p99 as order statistics; a distribution-free 95%
interval for p95 from binomial ranks (``tools.eval.stats``). A target is
met when the interval's upper end is at or below it (PROVISIONAL targets,
warm, concurrency 1, server side: 300 ms at 1,000 listed factories, 1 s at
10,000; the worst case never reaches the 2 s statement timeout).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import random
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

PROJECT = Path(__file__).resolve().parents[2]  # packly/
BENCH_HOST, BENCH_PORT, BENCH_DB = "127.0.0.1", 5436, "packly_bench"
BENCH_CONTAINER = "packly-p6-bench-postgres"  # proposed (O-8b), not approved yet
URL_VARIABLE = "PACKLY_BENCH_DATABASE_URL"
TARGETS_MS = {1000: 300.0, 10000: 1000.0}  # PROVISIONAL (A-9.13)
TIMEOUT_MS = 2000.0
SETTINGS_SHOWN = (
    "shared_buffers",
    "work_mem",
    "effective_cache_size",
    "random_page_cost",
    "jit",
    "max_parallel_workers_per_gather",
    "max_connections",
    "statement_timeout",
)


class Refused(SystemExit):
    def __init__(self, why: str) -> None:
        super().__init__(f"suggestions_bench: refused: {why}")


def bench_url() -> str:
    """The benchmark database URL, or refuse (never a dev or test database)."""
    url = os.environ.get(URL_VARIABLE, "")
    if not url:
        raise Refused(f"{URL_VARIABLE} is not set")
    parts = urlsplit(url)
    if not parts.scheme.startswith("postgresql"):
        raise Refused("not a PostgreSQL URL")
    if (parts.hostname, parts.port, parts.path.lstrip("/")) != (
        BENCH_HOST,
        BENCH_PORT,
        BENCH_DB,
    ):
        raise Refused(f"only {BENCH_HOST}:{BENCH_PORT}/{BENCH_DB} is allowed")
    for other in ("DATABASE_URL", "TEST_DATABASE_URL"):
        if os.environ.get(other) and urlsplit(os.environ[other])[1:3] == parts[1:3]:
            raise Refused(f"{URL_VARIABLE} equals {other}")
    return url


def isolate_settings(url: str) -> None:
    """Placeholders only, set before ``packly`` is imported; no ``.env``."""
    if any(name == "packly" or name.startswith("packly.") for name in sys.modules):
        raise Refused("packly was imported before the benchmark settings")
    os.chdir(tempfile.mkdtemp(prefix="packly-bench-"))
    if Path(".env").exists():  # pragma: no cover - a fresh directory
        raise Refused("unexpected .env in the working directory")
    os.environ.update(
        {
            "APP_ENV": "development",
            "DATABASE_URL": url,
            "REDIS_URL": "redis://127.0.0.1:1/0",  # never contacted
            "JWT_SECRET_KEY": "bench-placeholder-not-a-secret",
            "OTP_SECRET_KEY": "bench-placeholder-not-a-secret",
            "AUTH_ALLOWED_ORIGINS": "https://bench.invalid",
            "AUTH_COOKIE_SECURE": "false",
            "EMAIL_PROVIDER": "console",
        }
    )
    sys.path.insert(0, str(PROJECT))


# ───────────────────────── statistics ─────────────────────────


def order_statistic(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def p95_interval(values: list[float]) -> tuple[float, float, float]:
    from tools.eval.stats import quantile_ci_ranks

    low, high, coverage = quantile_ci_ranks(len(values), Fraction(95, 100))
    ordered = sorted(values)
    return ordered[low - 1], ordered[high - 1], float(coverage)


def summarize(cell: dict[str, Any], samples: list[dict[str, Any]]) -> dict[str, Any]:
    timed = [s for s in samples if s["outcome"] == "ok"]
    outcomes = Counter(s["outcome"] for s in samples)
    out: dict[str, Any] = cell | {"requests": len(samples), "outcomes": dict(outcomes)}
    if not timed:
        return out
    server = [s["server_ms"] for s in timed]
    client = [s["client_ms"] for s in timed]
    out |= {
        "n": len(timed),
        "server_ms": {
            "p50": order_statistic(server, 0.50),
            "p95": order_statistic(server, 0.95),
            "p99": order_statistic(server, 0.99),
            "max": max(server),
        },
        "client_ms": {
            "p50": order_statistic(client, 0.50),
            "p95": order_statistic(client, 0.95),
            "p99": order_statistic(client, 0.99),
        },
    }
    try:
        low, high, coverage = p95_interval(server)
        out["server_ms"]["p95_ci"] = {"low": low, "high": high, "coverage": coverage}
    except ValueError:
        out["server_ms"]["p95_ci"] = None
    target = (
        TARGETS_MS.get(cell["listed"])
        if cell["concurrency"] == 1 and not cell["worst"]
        else None
    )
    if target is not None and out["server_ms"]["p95_ci"]:
        out["target_ms"] = target
        out["meets"] = out["server_ms"]["p95_ci"]["high"] <= target
    if cell["worst"]:
        out["worst_case_never_times_out"] = (
            outcomes.get("suggestions_unavailable", 0) == 0 and max(server) < TIMEOUT_MS
        )
    return out


# ───────────────────────── environment record ─────────────────────────


def _run(*cmd: str) -> str:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=30, check=False
        ).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _ram_bytes() -> int | None:
    if sys.platform == "win32":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong)
                for n in (
                    "total",
                    "avail",
                    "page_total",
                    "page_avail",
                    "virtual_total",
                    "virtual_avail",
                    "ext",
                )
            ]

        status = Status()
        status.length = ctypes.sizeof(Status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
        return int(status.total)
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return None


async def environment(engine: Any) -> dict[str, Any]:
    from importlib.metadata import version

    import sqlalchemy as sa
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    async with engine.connect() as conn:
        pg = {"version": await conn.scalar(sa.text("SELECT version()"))}
        for name in SETTINGS_SHOWN:
            pg[name] = await conn.scalar(sa.text(f"SHOW {name}"))
        row = (
            await conn.execute(
                sa.text(
                    "SELECT datcollate, datctype, datlocprovider::text, datcollversion"
                    " FROM pg_database WHERE datname = current_database()"
                )
            )
        ).one()
        pg["collation"] = dict(row._mapping)
        pg["postmaster_start"] = str(
            await conn.scalar(sa.text("SELECT pg_postmaster_start_time()"))
        )
        alembic_current = await conn.scalar(
            sa.text("SELECT version_num FROM alembic_version")
        )
    head = ScriptDirectory.from_config(
        Config(str(PROJECT / "alembic.ini"))
    ).get_current_head()
    lock = PROJECT / "uv.lock"
    return {
        "host": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "ram_bytes": _ram_bytes(),
            "power_plan": _run("powercfg", "/getactivescheme")
            if sys.platform == "win32"
            else None,
            "docker": _run("docker", "version", "--format", "{{.Server.Version}}"),
            "container": BENCH_CONTAINER,
            "image": _run(
                "docker",
                "inspect",
                BENCH_CONTAINER,
                "--format",
                "{{.Config.Image}} {{.Image}}",
            ),
        },
        "postgres": pg,
        "schema": {
            "alembic_current": alembic_current,
            "repository_head": head,
            "at_head": alembic_current == head,
        },
        "code": {
            "git_sha": _run("git", "-C", str(PROJECT), "rev-parse", "HEAD"),
            "git_dirty": bool(_run("git", "-C", str(PROJECT), "status", "--porcelain")),
            "uv_lock_sha256": hashlib.sha256(lock.read_bytes()).hexdigest()
            if lock.exists()
            else None,
            "python": platform.python_version(),
            "sqlalchemy": sa.__version__,
            "asyncpg": version("asyncpg"),
        },
        "quota": "stubbed (no Redis): server time excludes the quota check",
        "disclaimer": "Benchmark-host evidence only; never a statement of production capacity.",
    }


# ───────────────────────── seeding ─────────────────────────


async def seed(url: str, params: Any) -> dict[str, Any]:
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from tools.bench import generator, writer

    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        assert await conn.scalar(sa.text("SELECT current_database()")) == BENCH_DB
        await conn.execute(sa.text("DROP SCHEMA public CASCADE"))
        await conn.execute(sa.text("CREATE SCHEMA public"))
    await engine.dispose()
    cfg = Config(str(PROJECT / "alembic.ini"))
    cfg.attributes["packly_expected_database_url"] = url
    await asyncio.to_thread(command.upgrade, cfg, "head")

    started = time.perf_counter()
    data = generator.build(params)
    engine = create_async_engine(url)
    async with AsyncSession(engine) as db:
        await writer.write(db, data)
        await db.commit()
    async with engine.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(sa.text("VACUUM ANALYZE"))
    await engine.dispose()
    return {
        "params": params.header(),
        "counts": data.counts(),
        "rfqs": {cell: [str(r) for r in ids] for cell, ids in data.rfqs.items()},
        "buyer_org_id": str(data.buyer_org_id),
        "buyer_user_id": str(data.buyer_user_id),
        "seconds": round(time.perf_counter() - started, 1),
    }


# ───────────────────────── measuring ─────────────────────────


@dataclass
class Rig:
    engine: Any
    sessions: Any
    ctx: Any
    service: Any


@contextmanager
def _captured() -> Any:
    from structlog.testing import capture_logs

    with capture_logs() as events:
        yield events


async def _request(rig: Rig, rfq_id: uuid.UUID) -> tuple[str, float]:
    from packly.core.errors import AppError

    started = time.perf_counter()
    async with rig.sessions() as db:
        try:
            page = await rig.service.suggest(
                db, rig.ctx, rfq_id, limit=rig.service.MAX_LIMIT
            )
            page.model_dump_json()
            outcome = "ok"
        except AppError as error:
            outcome = error.code
    return outcome, (time.perf_counter() - started) * 1000


async def _batch(rig: Rig, rfqs: list[uuid.UUID]) -> list[dict[str, Any]]:
    with _captured() as events:
        results = await asyncio.gather(*(_request(rig, r) for r in rfqs))
    server = {
        (e["rfq_id"], e["outcome"]): e.get("duration_ms")
        for e in events
        if e.get("event") == "factory_suggestions"
    }
    return [
        {
            "rfq_id": str(r),
            "outcome": outcome,
            "client_ms": round(client, 3),
            "server_ms": server.get((str(r), outcome))
            if outcome != "suggestions_unavailable"
            else None,
        }
        for r, (outcome, client) in zip(rfqs, results, strict=True)
    ]


def explain_sql(rfq_id: uuid.UUID, buyer_org_id: uuid.UUID, limit: int) -> str:
    """The matcher's statement with its values inlined, for EXPLAIN."""
    from sqlalchemy.dialects import postgresql

    from packly.modules.sourcing.matching import query

    statement = query.suggestions(rfq_id, buyer_org_id, limit=limit)
    return str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


async def explain(rig: Rig, rfq_id: uuid.UUID) -> Any:
    import sqlalchemy as sa

    sql = explain_sql(rfq_id, rig.ctx.org_id, rig.service.MAX_LIMIT)
    async with rig.engine.connect() as conn:
        await conn.execute(
            sa.text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        )
        plan = await conn.scalar(
            sa.text("EXPLAIN (ANALYZE, BUFFERS, TIMING, FORMAT JSON) " + sql)
        )
        await conn.rollback()
    return plan


async def measure(
    rig: Rig,
    cell: dict[str, Any],
    pool: list[uuid.UUID],
    *,
    n: int,
    warmup: int,
    rng: random.Random,
    out: Path,
    stamp: str,
) -> dict[str, Any]:
    c = cell["concurrency"]

    def draw() -> list[uuid.UUID]:
        return rng.sample(pool, c)  # distinct within a batch

    for _ in range(math.ceil(warmup / c)):
        await _batch(rig, draw())
    samples: list[dict[str, Any]] = []
    while len(samples) < n:
        samples.extend(await _batch(rig, draw()))
    samples = samples[:n]
    name = f"listed{cell['listed']}-{cell['rfq_cell']}-c{c}"
    with (out / f"bench-{stamp}.jsonl").open("a", encoding="utf-8") as f:
        for s in samples:
            f.write(json.dumps({"cell": name} | s) + "\n")
    explain_dir = out / "explain"
    explain_dir.mkdir(exist_ok=True)
    for k, rfq in enumerate(rng.sample(pool, min(20, len(pool)))):
        (explain_dir / f"{name}-{k:02d}.json").write_text(
            json.dumps(await explain(rig, rfq), indent=1), encoding="utf-8"
        )
    summary = summarize(cell, samples)
    if c > rig.service.SLOT_LIMIT:
        refused = summary["outcomes"].get("suggestions_unavailable", 0) / len(samples)
        summary["refused_share"] = refused
        summary["about_half_refused"] = 0.4 <= refused <= 0.6
    return summary


async def make_rig(url: str, seeded: dict[str, Any]) -> Rig:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from packly.core.config import get_settings
    from packly.core.tls import database_connect_args
    from packly.modules.identity.models import MembershipType, OrgType
    from packly.modules.sourcing.deps import SideContext
    from packly.modules.sourcing.matching import service

    async def no_quota(*args: Any, **kwargs: Any) -> None:
        return None

    service.require_quota = no_quota  # type: ignore[assignment]
    engine = create_async_engine(
        url, pool_pre_ping=True, connect_args=database_connect_args(get_settings())
    )
    ctx = SideContext(
        user_id=uuid.UUID(seeded["buyer_user_id"]),
        org_id=uuid.UUID(seeded["buyer_org_id"]),
        role=MembershipType.owner,
        org_type=OrgType.buyer,
    )
    return Rig(engine, async_sessionmaker(engine, expire_on_commit=False), ctx, service)


# ───────────────────────── command line ─────────────────────────


def _out(path: str) -> Path:
    out = Path(path).resolve()
    if out == PROJECT.parent or PROJECT.parent in out.parents:
        raise Refused(
            "--out must be outside the repository (artifacts are not committed)"
        )
    out.mkdir(parents=True, exist_ok=True)
    return out


def _state(path: str) -> Path:
    state = Path(path).resolve()
    if PROJECT.parent in state.parents:
        raise Refused("--state must be outside the repository")
    return state


async def main_async(args: argparse.Namespace) -> int:
    url = bench_url()
    # Resolve paths before isolate_settings changes the working directory.
    out = _out(args.out) if getattr(args, "out", None) else None
    state = _state(args.state)
    isolate_settings(url)
    from tools.bench.generator import Params

    if args.cmd == "seed":
        params = Params(seed=args.seed, listed=args.listed, worst=args.worst)
        result = await seed(url, params)
        state.write_text(json.dumps(result, indent=1), encoding="utf-8")
        print(json.dumps({k: v for k, v in result.items() if k != "rfqs"}, indent=1))
        return 0

    seeded = json.loads(state.read_text(encoding="utf-8"))
    rig = await make_rig(url, seeded)
    assert out is not None
    env = await environment(rig.engine)
    if args.cmd == "env":
        (out / "environment.json").write_text(
            json.dumps(env, indent=1), encoding="utf-8"
        )
        print(json.dumps(env, indent=1))
        return 0
    stamp = f"{env['code']['git_sha'][:12]}-{seeded['params']['seed']}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    listed = seeded["params"]["listed"]
    worst = seeded["params"]["worst"]
    rng = random.Random(seeded["params"]["seed"])
    summaries = []
    if args.cmd == "cold":
        started = await rig.engine.connect()
        import sqlalchemy as sa

        uptime = await started.scalar(
            sa.text("SELECT extract(epoch FROM now() - pg_postmaster_start_time())")
        )
        await started.close()
        if uptime > 300:
            raise Refused(
                "cold runs need a freshly restarted benchmark container (< 5 min)"
            )
        for cell_name, ids in seeded["rfqs"].items():
            pool = [uuid.UUID(r) for r in ids][:30]
            samples = []
            for rfq in pool:
                samples.extend(await _batch(rig, [rfq]))
            summaries.append(
                summarize(
                    {
                        "listed": listed,
                        "rfq_cell": cell_name,
                        "concurrency": 1,
                        "worst": worst,
                        "cold": True,
                    },
                    samples,
                )
            )
    else:
        for cell_name, ids in seeded["rfqs"].items():
            if (
                args.items
                and not worst
                and int(cell_name.removeprefix("items")) not in args.items
            ):
                continue
            pool = [uuid.UUID(r) for r in ids]
            for c in args.concurrency:
                cell = {
                    "listed": listed,
                    "rfq_cell": cell_name,
                    "concurrency": c,
                    "worst": worst,
                }
                summaries.append(
                    await measure(
                        rig,
                        cell,
                        pool,
                        n=args.n,
                        warmup=args.warmup,
                        rng=rng,
                        out=out,
                        stamp=stamp,
                    )
                )
                print(json.dumps(summaries[-1]), flush=True)
    summary = {
        "header": env
        | {"seed_state": {k: v for k, v in seeded.items() if k != "rfqs"}},
        "cells": summaries,
    }
    (out / f"summary-{stamp}{'-cold' if args.cmd == 'cold' else ''}.json").write_text(
        json.dumps(summary, indent=1), encoding="utf-8"
    )
    await rig.engine.dispose()
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="suggestions_bench")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seed")
    s.add_argument("--listed", type=int, required=True, choices=(100, 1000, 10000))
    s.add_argument("--seed", type=int, default=6001)
    s.add_argument("--worst", action="store_true")
    s.add_argument(
        "--state",
        required=True,
        help="where to write the seed state (outside the repository)",
    )
    for name in ("env", "run", "cold"):
        r = sub.add_parser(name)
        r.add_argument("--out", required=True)
        r.add_argument("--state", required=True)
        if name == "run":
            r.add_argument("--items", type=int, nargs="*", default=[])
            r.add_argument("--concurrency", type=int, nargs="+", default=[1, 2, 4])
            r.add_argument("--n", type=int, default=500)
            r.add_argument("--warmup", type=int, default=50)
    return p


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(main_async(parser().parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
