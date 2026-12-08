"""``python -m packly.worker``: run a job worker (Phase 3, Step 3.1).

Same image and configuration as the API. SIGTERM/SIGINT stop claiming and
drain running jobs for ``--drain-seconds``; jobs still running are released
and retried by another worker.
"""

import argparse
import asyncio
import signal
import sys

import structlog

from packly.core.config import get_settings
from packly.core.logging import setup_logging
from packly.runtime.jobs.kinds import load_all
from packly.runtime.jobs.registry import QUEUES
from packly.runtime.jobs.worker import Worker, select_kinds

log = structlog.get_logger("worker")


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m packly.worker")
    parser.add_argument(
        "--queues",
        default="default,email,maintenance",
        help=f"comma-separated subset of {','.join(QUEUES)}",
    )
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--drain-seconds", type=float, default=30.0)
    parser.add_argument(
        "--health-port",
        type=int,
        default=9101,
        help="internal /healthz, /readyz and /metrics port (0 = off)",
    )
    parser.add_argument(
        "--health-host",
        default="127.0.0.1",
        help="interface for the health port; never publish it to the internet",
    )
    args = parser.parse_args(argv)
    queues = tuple(q.strip() for q in args.queues.split(",") if q.strip())
    unknown = set(queues) - set(QUEUES)
    if not queues or unknown:
        parser.error("unknown queue in --queues")
    if not 1 <= args.concurrency <= 64:
        parser.error("--concurrency must be 1..64")
    if args.health_port and not 1024 <= args.health_port <= 65535:
        parser.error("--health-port must be 0 or 1024..65535")
    args.queues = queues
    return args


def health_routes(worker: Worker, engine) -> dict:
    """/healthz: the claim loop is turning. /readyz: also the database answers
    and the LISTEN connection is open. /metrics: Prometheus text."""
    from sqlalchemy import text

    from packly.core.internal_server import metrics_handler

    async def healthz():
        alive, _ = worker.health(asyncio.get_running_loop().time())
        return (200, "text/plain", "ok") if alive else (503, "text/plain", "stalled")

    async def readyz():
        _alive, ready = worker.health(asyncio.get_running_loop().time())
        if ready:
            try:
                async with asyncio.timeout(2), engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
            except Exception:  # noqa: BLE001 - not ready, nothing else to say
                ready = False
        return (
            (200, "text/plain", "ready") if ready else (503, "text/plain", "not ready")
        )

    return {"/healthz": healthz, "/readyz": readyz, "/metrics": metrics_handler}


async def main(argv: list[str]) -> int:
    args = parse(argv)
    get_settings()  # refuse a bad configuration before anything else
    load_all()
    from packly.core.db import engine  # after settings validation

    worker = Worker(
        engine,
        queues=args.queues,
        concurrency=args.concurrency,
        drain_s=args.drain_seconds,
        kinds=select_kinds(args.queues),
        schedule_interval_s=30.0 if "maintenance" in args.queues else None,
    )
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(signum, worker.stop)
        except (NotImplementedError, RuntimeError):  # Windows
            signal.signal(signum, lambda *_: loop.call_soon_threadsafe(worker.stop))
    server = None
    if args.health_port:
        from packly.core.internal_server import InternalServer

        server = InternalServer(
            health_routes(worker, engine), args.health_host, args.health_port
        )
        await server.start()
    sampler = asyncio.create_task(worker.sample_loop(), name="metrics-sample")
    try:
        await worker.run()
    finally:
        sampler.cancel()
        await asyncio.gather(sampler, return_exceptions=True)
        if server is not None:
            await server.stop()
        await engine.dispose()
    return 0


if __name__ == "__main__":
    setup_logging("INFO")
    sys.exit(asyncio.run(main(sys.argv[1:])))
