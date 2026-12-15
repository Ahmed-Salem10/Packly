"""The database clock and Cairo calendar (PD5-43; architecture section 4.3).

Every deadline and Cairo-date decision uses ``db_clock``: a separate
``SELECT clock_timestamp()`` run AFTER the transaction's locks. Inside a
locking ``SELECT … FOR SHARE`` the select list may be computed before the
lock wait, and ``now()`` is the transaction start; both can accept a
submission that waited past the deadline. The application server's clock is
never used. Cairo conversions run in PostgreSQL (its tz data), never in
Python.
"""

from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

CAIRO = "Africa/Cairo"


async def db_clock(session: AsyncSession) -> datetime:
    """The database clock now; call after taking every lock."""
    value = await session.scalar(text("SELECT clock_timestamp()"))
    assert value is not None
    return value


async def cairo_date(session: AsyncSession, at: datetime) -> date:
    """The Cairo calendar date of an instant."""
    value = await session.scalar(
        text("SELECT (CAST(:t AS timestamptz) AT TIME ZONE 'Africa/Cairo')::date"),
        {"t": at},
    )
    assert value is not None
    return value


async def cairo_today(session: AsyncSession) -> date:
    """Today's Cairo date by the database clock (its own statement)."""
    return await cairo_date(session, await db_clock(session))


def _offset(seconds: int) -> str:
    sign = "+" if seconds >= 0 else "-"
    seconds = abs(seconds)
    return f"{sign}{seconds // 3600:02d}:{seconds % 3600 // 60:02d}"


async def cairo_wall_times(
    session: AsyncSession, instants: list[datetime | None]
) -> list[str | None]:
    """Cairo wall time with its UTC offset (``2026-05-01T12:00:00+03:00``),
    computed by PostgreSQL, one statement for the whole list."""
    present = [t for t in instants if t is not None]
    if not present:
        return [None] * len(instants)
    rows = (
        await session.execute(
            text(
                "SELECT to_char(t AT TIME ZONE 'Africa/Cairo',"
                " 'YYYY-MM-DD\"T\"HH24:MI:SS'),"
                " extract(epoch FROM (t AT TIME ZONE 'Africa/Cairo')"
                "   - (t AT TIME ZONE 'UTC'))::int"
                " FROM unnest(CAST(:ts AS timestamptz[])) WITH ORDINALITY AS u(t, n)"
                " ORDER BY n"
            ),
            {"ts": present},
        )
    ).all()
    walls = iter(f"{wall}{_offset(int(off))}" for wall, off in rows)
    return [next(walls) if t is not None else None for t in instants]
