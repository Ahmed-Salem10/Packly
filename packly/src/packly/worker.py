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
    args = parser.parse_args(argv)
    queues = tuple(q.strip() for q in args.queues.split(",") if q.strip())
    unknown = set(queues) - set(QUEUES)
    if not queues or unknown:
        parser.error("unknown queue in --queues")
    if not 1 <= args.concurrency <= 64:
        parser.error("--concurrency must be 1..64")
    args.queues = queues
    return args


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
    try:
        await worker.run()
    finally:
        await engine.dispose()
    return 0


if __name__ == "__main__":
    setup_logging("INFO")
    sys.exit(asyncio.run(main(sys.argv[1:])))
