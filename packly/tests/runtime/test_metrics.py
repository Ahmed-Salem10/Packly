"""Phase 3, Step 3.3: metrics and worker health."""

import asyncio
import uuid

import httpx
import pytest
from fastapi import FastAPI

from packly.core import metrics
from packly.core.internal_server import InternalServer, metrics_handler
from packly.core.middleware import access_log_middleware
from packly.worker import health_routes
from tests.runtime import test_jobs
from tests.runtime.test_jobs import BEHAVIOUR, add, run_until_idle, worker

engine = test_jobs.engine


# ───────────────────────── label safety ─────────────────────────
@pytest.mark.parametrize(
    "value",
    [
        str(uuid.uuid4()),
        uuid.uuid4().hex,
        "person@example.com",
        "/v1/organizations/0190c3f2-7a1b-7c3d-8e4f-123456789abc",
        "order 12345678",
        "free text with spaces",
        "x" * 65,
        "a1b2c3d4e5f6a7b8c9d0",
    ],
)
def test_data_shaped_label_values_become_other(value):
    assert metrics.safe_label(value) == metrics.OTHER


@pytest.mark.parametrize(
    "value",
    [
        "/v1/organizations/{org_id}/members",
        "email.send",
        "2xx",
        "GET",
        "default",
        "unhandled:ValueError",
    ],
)
def test_bounded_label_values_are_kept(value):
    assert metrics.safe_label(value) == value


def test_label_names_are_fixed():
    c = metrics.Counter("t_total", "t", ("kind",))
    with pytest.raises(ValueError):
        c.inc(kind="a", organization_id="x")


def test_exposition_format():
    registry = metrics.Registry()
    c = registry.register(metrics.Counter("t_events_total", "Events.", ("kind",)))
    h = registry.register(
        metrics.Histogram("t_seconds", "Time.", ("kind",), buckets=(0.1, 1))
    )
    c.inc(kind="a")
    c.inc(2, kind="a")
    h.observe(0.05, kind="a")
    h.observe(0.5, kind="a")
    h.observe(5, kind="a")
    text = registry.render()
    assert "# TYPE t_events_total counter" in text
    assert 't_events_total{kind="a"} 3' in text
    assert 't_seconds_bucket{kind="a",le="0.1"} 1' in text
    assert 't_seconds_bucket{kind="a",le="1"} 2' in text
    assert 't_seconds_bucket{kind="a",le="+Inf"} 3' in text
    assert 't_seconds_count{kind="a"} 3' in text


def test_sampled_gauge_replace_drops_vanished_series():
    g = metrics.Gauge("t_g", "g", ("queue",))
    g.replace([({"queue": "a"}, 1), ({"queue": "b"}, 2)])
    g.replace([({"queue": "a"}, 3)])
    assert g.value(queue="a") == 3 and g.value(queue="b") is None


# ───────────────────────── HTTP metrics ─────────────────────────
async def test_http_metrics_use_the_route_template_not_the_id():
    from starlette.middleware.base import BaseHTTPMiddleware

    app = FastAPI()
    app.add_middleware(BaseHTTPMiddleware, dispatch=access_log_middleware)

    @app.get("/t/things/{thing_id}")
    async def thing(thing_id: str):
        return {}

    secret_id = str(uuid.uuid4())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    ) as client:
        await client.get(f"/t/things/{secret_id}")
        await client.get(f"/nowhere/{secret_id}")
    assert (
        metrics.HTTP_REQUESTS.value(
            method="GET", route="/t/things/{thing_id}", status_class="2xx"
        )
        >= 1
    )
    assert (
        metrics.HTTP_REQUESTS.value(method="GET", route="unmatched", status_class="4xx")
        >= 1
    )
    assert secret_id not in metrics.REGISTRY.render()


# ───────────────────────── job metrics ─────────────────────────
async def test_job_metrics_count_enqueue_outcomes_and_states(engine):
    before_ok = metrics.JOBS_FINISHED.value(kind="test.item", outcome="succeeded")
    before_dead = metrics.JOBS_FINISHED.value(kind="test.item", outcome="dead")
    before_enq = metrics.JOBS_ENQUEUED.value(kind="test.item", queue="default")
    BEHAVIOUR[2] = "permanent"
    await add(engine, 1)
    await add(engine, 2)
    await run_until_idle(worker(engine))
    assert (
        metrics.JOBS_ENQUEUED.value(kind="test.item", queue="default") == before_enq + 2
    )
    assert (
        metrics.JOBS_FINISHED.value(kind="test.item", outcome="succeeded")
        == before_ok + 1
    )
    assert (
        metrics.JOBS_FINISHED.value(kind="test.item", outcome="dead") == before_dead + 1
    )
    assert metrics.JOB_DURATION.count(kind="test.item") >= 2

    from packly.runtime.jobs.worker import sample_queue_metrics

    await add(engine, 3)
    await sample_queue_metrics(test_jobs.sessions_for(engine))
    assert (
        metrics.JOBS_BY_STATE.value(queue="default", kind="test.item", status="queued")
        == 1
    )
    assert (
        metrics.JOBS_BY_STATE.value(queue="default", kind="test.item", status="dead")
        == 1
    )
    assert (metrics.JOBS_OLDEST_QUEUED.value(queue="default") or 0) >= 0
    rendered = metrics.REGISTRY.render()
    for value in ("payload", "@", "organization_id"):
        assert value not in rendered


# ───────────────────────── internal server and worker health ─────────────────────────
async def _get(port: int, path: str, method: str = "GET") -> tuple[int, str]:
    async with httpx.AsyncClient() as client:
        response = await client.request(method, f"http://127.0.0.1:{port}{path}")
    return response.status_code, response.text


async def test_internal_server_serves_only_get_on_known_paths():
    server = InternalServer({"/metrics": metrics_handler}, "127.0.0.1", 0)
    await server.start()
    try:
        status, body = await _get(server.bound_port, "/metrics")
        assert status == 200 and "# TYPE http_requests_total counter" in body
        assert (await _get(server.bound_port, "/metrics", "POST"))[0] == 405
        assert (await _get(server.bound_port, "/admin"))[0] == 404
    finally:
        await server.stop()


async def test_internal_server_drops_a_client_that_never_sends_headers():
    server = InternalServer({"/metrics": metrics_handler}, "127.0.0.1", 0)
    await server.start()
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", server.bound_port)
        writer.write(b"GET /metrics HTTP/1.1\r\n")  # never finishes
        data = await asyncio.wait_for(reader.read(), 10)
        assert data == b""  # closed after the read deadline, no response
        writer.close()
    finally:
        await server.stop()


async def test_worker_health_reflects_the_loop_and_listen_state(engine):
    w = worker(engine)
    w.poll_interval_s = 0.05
    server = InternalServer(health_routes(w, engine), "127.0.0.1", 0)
    await server.start()
    try:
        assert (await _get(server.bound_port, "/healthz"))[0] == 503  # never ran
        runner = asyncio.create_task(w.run())
        for _ in range(200):
            if w.listening:
                break
            await asyncio.sleep(0.02)
        assert (await _get(server.bound_port, "/healthz"))[0] == 200
        assert (await _get(server.bound_port, "/readyz"))[0] == 200
        w.listening = False  # LISTEN connection lost
        assert (await _get(server.bound_port, "/readyz"))[0] == 503
        w.stop()
        await asyncio.wait_for(runner, 10)
    finally:
        await server.stop()


def test_metrics_port_is_validated():
    from packly.core.config import ConfigError, Settings

    with pytest.raises(ConfigError, match="METRICS_PORT"):
        Settings(metrics_port=80)  # type: ignore[call-arg]
