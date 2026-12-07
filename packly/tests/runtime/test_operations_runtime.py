"""Phase 3, Step 3.7: tenant fairness and a full long operation
(committed rows in the test database, removed afterwards)."""

import asyncio
import uuid
from collections import Counter

import pytest
from sqlalchemy import func, select, text

from packly.runtime.jobs.enqueue import enqueue
from packly.runtime.jobs.models import Jobs
from packly.runtime.jobs.registry import (
    REGISTRY,
    JobCancelled,
    JobPayload,
    TransientJobError,
    job_kind,
)
from packly.runtime.jobs.worker import Worker
from tests.runtime import test_jobs
from tests.runtime.test_jobs import sessions_for

engine = test_jobs.engine

GATE = asyncio.Event()
STAGE_LOG: list[tuple[str, int]] = []
CHECKPOINTS: dict[tuple[str, str], int] = {}  # (document, stage) -> version written
FLAKY: Counter = Counter()


class Fair(JobPayload):
    n: int


async def _gated(ctx, payload: Fair):
    await GATE.wait()
    return {"n": payload.n}


class Stage(JobPayload):
    document: str
    stage: int
    total: int


async def _stage(ctx, payload: Stage):
    """One stage of the test pipeline (design 12.3): checks cancel between
    steps, writes its output keyed by (document, stage) so a retry
    overwrites, then enqueues the next stage once (dedupe key)."""
    if await ctx.cancel_requested():
        raise JobCancelled
    key = (payload.document, str(payload.stage))
    if payload.stage == 2 and FLAKY[payload.document] == 0:
        FLAKY[payload.document] += 1
        CHECKPOINTS[key] = CHECKPOINTS.get(key, 0) + 1  # partial write...
        raise TransientJobError("provider_503", retry_after=0)  # ...then a failure
    CHECKPOINTS[key] = 1  # overwrite, never append
    STAGE_LOG.append((payload.document, payload.stage))
    await ctx.progress(
        done=payload.stage, total=payload.total, stage=f"stage-{payload.stage}"
    )
    if payload.stage < payload.total:
        async with ctx.sessions() as session, session.begin():
            await enqueue(
                session,
                "test.pipeline",
                {
                    "document": payload.document,
                    "stage": payload.stage + 1,
                    "total": payload.total,
                },
                organization_id=ctx.organization_id,
                dedupe_key=f"{payload.document}:{payload.stage + 1}:v1",
            )
    return {"stage": payload.stage}


if "test.fair" not in REGISTRY:
    job_kind("test.fair", Fair, queue="ai", max_running_per_org=1, operation=True)(
        _gated
    )
    job_kind(
        "test.pipeline",
        Stage,
        queue="ai",
        operation=True,
        cancellable=True,
        max_attempts=3,
        backoff_base_s=0.01,
        backoff_cap_s=0.01,
    )(_stage)


@pytest.fixture
async def orgs(engine):
    ids = [uuid.uuid4(), uuid.uuid4()]
    async with sessions_for(engine)() as s, s.begin():
        for org_id in ids:
            await s.execute(
                text(
                    "INSERT INTO organizations (id, name, type, verified, created_at, updated_at)"
                    " VALUES (:i, :n, 'buyer', false, now(), now())"
                ),
                {"i": org_id, "n": f"fair-{org_id.hex[:6]}"},
            )
    GATE.clear()
    STAGE_LOG.clear()
    CHECKPOINTS.clear()
    FLAKY.clear()
    yield ids
    GATE.set()
    async with sessions_for(engine)() as s, s.begin():
        await s.execute(
            text("DELETE FROM organizations WHERE id = ANY(:i)"), {"i": ids}
        )


def _ai_worker(engine, concurrency=4) -> Worker:
    kinds = {k: REGISTRY[k] for k in ("test.fair", "test.pipeline")}
    return Worker(
        engine,
        queues=("ai",),
        kinds=kinds,
        concurrency=concurrency,
        poll_interval_s=0.05,
    )


async def _running_by_org(engine) -> Counter:
    async with sessions_for(engine)() as s:
        rows = (
            await s.execute(
                select(Jobs.organization_id, func.count())
                .where(Jobs.status == "running", Jobs.kind == "test.fair")
                .group_by(Jobs.organization_id)
            )
        ).all()
    return Counter({org: n for org, n in rows})


async def test_a_flooding_tenant_cannot_take_every_slot(engine, orgs):
    flood, small = orgs
    async with sessions_for(engine)() as s, s.begin():
        for n in range(20):  # the flood is older: first in plain priority order
            await enqueue(s, "test.fair", {"n": n}, organization_id=flood)
    async with sessions_for(engine)() as s, s.begin():
        for n in range(2):
            await enqueue(s, "test.fair", {"n": 100 + n}, organization_id=small)
    w = _ai_worker(engine)
    await w.run_once()
    assert await _running_by_org(engine) == Counter({flood: 1, small: 1})
    GATE.set()
    await w.wait_idle()


async def test_concurrent_workers_respect_the_per_tenant_limit(engine, orgs):
    flood, small = orgs
    async with sessions_for(engine)() as s, s.begin():
        for n in range(10):
            await enqueue(s, "test.fair", {"n": n}, organization_id=flood)
            await enqueue(s, "test.fair", {"n": 50 + n}, organization_id=small)
    workers = [_ai_worker(engine) for _ in range(4)]
    await asyncio.gather(*(w.run_once() for w in workers))
    assert await _running_by_org(engine) == Counter({flood: 1, small: 1})
    GATE.set()
    for w in workers:
        await w.wait_idle()
    # As slots free up, the next job of each tenant runs, one at a time.
    for _ in range(40):
        await asyncio.gather(*(w.run_once() for w in workers))
        for w in workers:
            await w.wait_idle()
    async with sessions_for(engine)() as s:
        done = await s.scalar(
            select(func.count())
            .select_from(Jobs)
            .where(Jobs.kind == "test.fair", Jobs.status == "succeeded")
        )
    assert done == 20


async def test_a_multi_stage_operation_with_retry_progress_and_checkpoints(
    engine, orgs
):
    org = orgs[0]
    async with sessions_for(engine)() as s, s.begin():
        first = await enqueue(
            s,
            "test.pipeline",
            {"document": "doc-1", "stage": 1, "total": 3},
            organization_id=org,
            dedupe_key="doc-1:1:v1",
        )
    w = _ai_worker(engine)
    for _ in range(60):
        await w.run_once()
        await w.wait_idle()
        async with sessions_for(engine)() as s:
            open_ = await s.scalar(
                select(func.count())
                .select_from(Jobs)
                .where(
                    Jobs.kind == "test.pipeline", Jobs.status.in_(("queued", "running"))
                )
            )
        if not open_:
            break
        await asyncio.sleep(0.02)
    assert STAGE_LOG == [("doc-1", 1), ("doc-1", 2), ("doc-1", 3)]
    assert CHECKPOINTS == {
        ("doc-1", "1"): 1,
        ("doc-1", "2"): 1,
        ("doc-1", "3"): 1,
    }  # overwritten
    async with sessions_for(engine)() as s:
        rows = (
            await s.execute(
                select(Jobs.status, Jobs.attempts, Jobs.progress)
                .where(Jobs.kind == "test.pipeline")
                .order_by(Jobs.created_at)
            )
        ).all()
    assert [r.status for r in rows] == ["succeeded"] * 3
    assert [r.attempts for r in rows] == [1, 2, 1]  # stage 2 was retried once
    assert rows[-1].progress == {"done": 3, "total": 3, "stage": "stage-3"}
    assert first is not None


async def test_cancelling_a_pipeline_stops_further_stages(engine, orgs):
    org = orgs[0]
    async with sessions_for(engine)() as s, s.begin():
        await enqueue(
            s,
            "test.pipeline",
            {"document": "doc-2", "stage": 1, "total": 3},
            organization_id=org,
            dedupe_key="doc-2:1:v1",
        )
    w = _ai_worker(engine)
    await w.run_once()
    await w.wait_idle()  # stage 1 done, stage 2 queued
    async with sessions_for(engine)() as s, s.begin():
        await s.execute(
            text(
                "UPDATE jobs SET cancel_requested = true WHERE kind = 'test.pipeline'"
                " AND status IN ('queued', 'running')"
            )
        )
    from packly.runtime.jobs.worker import reap_expired

    await reap_expired(sessions_for(engine))  # the sweep closes the queued stage
    await w.run_once()
    await w.wait_idle()
    assert STAGE_LOG == [("doc-2", 1)]
    async with sessions_for(engine)() as s:
        statuses = (
            await s.scalars(
                select(Jobs.status)
                .where(Jobs.kind == "test.pipeline")
                .order_by(Jobs.created_at)
            )
        ).all()
    assert statuses == ["succeeded", "cancelled"]
