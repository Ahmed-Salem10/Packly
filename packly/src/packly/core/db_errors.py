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
    if isinstance(error, (sa_exc.OperationalError, sa_exc.InterfaceError)):
        return True
    return isinstance(error, sa_exc.DBAPIError) and bool(error.connection_invalidated)


def service_unavailable() -> AppError:
    return AppError(
        "service_unavailable",
        "The service is temporarily unavailable. Try again later.",
        status=503,
    )
