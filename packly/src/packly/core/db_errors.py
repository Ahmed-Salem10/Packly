"""Which database failures mean "unavailable" (503) during authentication (D22).

Only connectivity failures are mapped to 503. Every other exception, including
programming and data errors, propagates to the generic 500 handler so a bug is
never disguised as an outage (design 5.2).
"""

from sqlalchemy import exc as sa_exc

from packly.core.errors import AppError


def is_db_unavailable(error: BaseException) -> bool:
    if isinstance(error, OSError):  # ConnectionError, built-in TimeoutError, ...
        return True
    if isinstance(error, sa_exc.TimeoutError):  # connection pool exhausted
        return True
    # A transaction conflict is not an outage. SQLAlchemy 2.1.10 wraps an
    # asyncpg deadlock as OperationalError; check the SQLSTATE first.
    if isinstance(error, sa_exc.DBAPIError) and _sqlstate(error) in CONFLICT_SQLSTATES:
        return False
    if isinstance(error, (sa_exc.OperationalError, sa_exc.InterfaceError)):
        return True
    if isinstance(error, sa_exc.DBAPIError):
        if error.connection_invalidated:
            return True
        # Phase 3, Step 3.0 (D3.11): a statement or lock timeout means the
        # database is overloaded or a lock is held too long, not a bug.
        return _sqlstate(error) in TIMEOUT_SQLSTATES
    return False


# 57014 query_canceled (statement_timeout), 55P03 lock_not_available
# (lock_timeout).
TIMEOUT_SQLSTATES = frozenset({"57014", "55P03"})

# 40P01 deadlock_detected, 40001 serialization_failure: transaction
# conflicts (one side rolls back), never "database unavailable".
CONFLICT_SQLSTATES = frozenset({"40P01", "40001"})


def sqlstate(error: "sa_exc.DBAPIError") -> str | None:
    """The PostgreSQL SQLSTATE of a wrapped driver error, if it has one."""
    return _sqlstate(error)


def _sqlstate(error: "sa_exc.DBAPIError") -> str | None:
    original = error.orig
    for attribute in ("sqlstate", "pgcode"):
        value = getattr(original, attribute, None)
        if isinstance(value, str):
            return value
    cause = getattr(original, "__cause__", None)
    value = getattr(cause, "sqlstate", None)
    return value if isinstance(value, str) else None


def service_unavailable() -> AppError:
    return AppError(
        "service_unavailable",
        "The service is temporarily unavailable. Try again later.",
        status=503,
    )
