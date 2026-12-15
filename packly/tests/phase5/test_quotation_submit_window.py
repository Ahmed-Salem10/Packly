"""P0 (post-merge CI, run 49598060518): which database errors from the
quotation submit write mean "the deadline passed".

Only the submit trigger's exact refusal message (``quotation_revision_submit``,
migration f2a6c8e4b1d7), with SQLSTATE 23514 and the submitted RFQ's ID, is
translated to 409 ``deadline_passed``. Everything else stays an internal error.
The real driver objects are checked in
``tests/phase5/test_sourcing_concurrency.py`` (``test_c03b_*``).
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from packly.modules.sourcing.quotation_service import _is_submit_window_refusal

RFQ = uuid.UUID("01a27ab0-7845-7e56-a61b-d4a6779a333d")
OTHER = uuid.UUID("01a27ab0-7845-7e56-a61b-d4a6779a3330")
REVISION = uuid.UUID("01a27ab0-7905-73f3-a16e-ad6ca53804a0")
WINDOW = f"quotation_revisions: RFQ {RFQ} is not open for quotations"


class _Server(Exception):
    """Stands in for the asyncpg error (``.message``, ``.sqlstate``)."""

    def __init__(self, message: str, sqlstate: str):
        super().__init__(message)
        self.message = message
        self.sqlstate = sqlstate


class _Driver(Exception):
    """Stands in for SQLAlchemy's asyncpg adapter error (``.sqlstate``)."""

    def __init__(self, cause: _Server | None, sqlstate: str | None):
        super().__init__(str(cause))
        self.sqlstate = sqlstate
        self.__cause__ = cause


def _error(message: str | None, sqlstate: str = "23514") -> IntegrityError:
    cause = _Server(message, sqlstate) if message is not None else None
    return IntegrityError(
        "UPDATE quotation_revisions ...", {}, _Driver(cause, sqlstate)
    )


def test_the_deadline_refusal_of_this_rfq_is_recognised():
    assert _is_submit_window_refusal(_error(WINDOW), RFQ) is True


@pytest.mark.parametrize(
    "message",
    [
        f"quotation_revisions: revision {REVISION} has no line",
        f"quotation_revisions: revision {REVISION} sums do not match",
        f"quotation_revisions: revision {REVISION} has unflagged deviations",
        f"quotation_revisions: revision {REVISION} has a shipping charge on ex works",
        f"quotations: revision {REVISION} is submitted and cannot change",
        WINDOW + " (extra)",
        "prefix " + WINDOW,
        WINDOW.upper(),
    ],
)
def test_other_check_violations_are_not_the_deadline(message):
    assert _is_submit_window_refusal(_error(message), RFQ) is False


@pytest.mark.parametrize("sqlstate", ["23505", "23503", "23502", "P0001", None])
def test_the_message_with_another_sqlstate_is_not_the_deadline(sqlstate):
    assert _is_submit_window_refusal(_error(WINDOW, sqlstate), RFQ) is False  # type: ignore[arg-type]


def test_the_refusal_of_another_rfq_is_not_this_deadline():
    assert _is_submit_window_refusal(_error(WINDOW), OTHER) is False


def test_an_error_without_a_server_message_is_not_the_deadline():
    assert _is_submit_window_refusal(_error(None), RFQ) is False
