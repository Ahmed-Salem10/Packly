"""Session cleanup (Step 2.1 design 14.4). OPERATOR COMMAND.

Deletes sessions that ended (revoked or expired) more than 30 days ago,
with their refresh tokens (ON DELETE CASCADE), and erases recovery data whose
window has passed. It acts on the database named by the application's
settings (DATABASE_URL), so run it deliberately, in the target environment:

    uv run python scripts/cleanup_sessions.py [--retention-days N]

Prints only the two counts. Scheduling it needs hosting (pre-launch item).
Users, organizations and memberships are never touched.
"""

import argparse
import asyncio
import sys


async def _run(retention_days: int) -> tuple[int, int]:
    from packly.core.db import engine, sessionlocal
    from packly.modules.identity.sessions import SessionService

    try:
        async with sessionlocal() as session:
            return await SessionService(session).cleanup(retention_days)
    finally:
        await engine.dispose()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--retention-days", type=int, default=30)
    args = parser.parse_args(argv)
    if args.retention_days < 1:
        parser.error("--retention-days must be at least 1")
    deleted, cleared = asyncio.run(_run(args.retention_days))
    print(f"sessions deleted: {deleted}; recoveries cleared: {cleared}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
