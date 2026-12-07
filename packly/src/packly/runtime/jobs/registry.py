"""Job kinds, their payload models and handlers (design 7.2, 8.1, 8.4).

A kind is registered once, at import, with :func:`job_kind`. Enqueueing an
unknown kind, or a payload that does not match the kind's model, fails at
enqueue time inside the caller's transaction, not later in a worker.
"""

import random
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

QUEUES = ("default", "email", "maintenance", "ai")


class JobPayload(BaseModel):
    """Base for payload models: ids and small values only, no extra keys."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class JobDeferred(Exception):
    """Not attempted: run again after ``delay_s`` without using an attempt.

    For work that was refused before it started, such as a provider behind an
    open circuit breaker. The job stays queued as long as the condition lasts;
    ``jobs_oldest_queued_seconds`` shows it.
    """

    def __init__(self, code: str, delay_s: float) -> None:
        super().__init__(code)
        self.code = code[:64]
        self.delay_s = max(1.0, float(delay_s))


class TransientJobError(Exception):
    """Retry later (timeouts, provider 5xx/429, a dependency down).

    ``code`` is a short classified identifier stored on the job; it is never
    provider text. ``retry_after`` (seconds) is a floor for the next delay.
    """

    def __init__(self, code: str, retry_after: float | None = None) -> None:
        super().__init__(code)
        self.code = code[:64]
        self.retry_after = retry_after


class JobCancelled(Exception):
    """Raised by a handler that saw ``ctx.cancel_requested()``: the job ends
    ``cancelled`` (cooperative cancellation, design 12.1)."""


class PermanentJobError(Exception):
    """Do not retry (invalid input, target gone, provider 4xx): job is dead."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code[:64]


@dataclass
class JobContext:
    job_id: uuid.UUID
    kind: str
    attempt: int
    max_attempts: int
    organization_id: uuid.UUID | None
    actor_user_id: uuid.UUID | None
    correlation_id: str | None
    sessions: async_sessionmaker[AsyncSession]
    report_progress: Callable[[dict[str, Any]], Awaitable[None]] = field(repr=False)
    is_cancel_requested: Callable[[], Awaitable[bool]] = field(repr=False)

    async def progress(
        self, *, done: int, total: int | None = None, stage: str | None = None
    ) -> None:
        """Record progress for the operation API (Step 3.7)."""
        value: dict[str, Any] = {"done": done}
        if total is not None:
            value["total"] = total
        if stage is not None:
            value["stage"] = stage[:64]
        await self.report_progress(value)

    async def cancel_requested(self) -> bool:
        return await self.is_cancel_requested()


Handler = Callable[[JobContext, Any], Awaitable[dict[str, Any] | None]]


@dataclass(frozen=True)
class JobKind:
    name: str
    payload: type[JobPayload]
    handler: Handler
    queue: str = "default"
    max_attempts: int = 5
    timeout_s: float = 30.0
    lease_s: float = 90.0
    backoff_base_s: float = 10.0
    backoff_cap_s: float = 3600.0
    # Step 3.7: exposed through /v1/operations (members of the job's
    # organization); only kinds whose result is a safe summary set this.
    operation: bool = False
    # Owners may cancel it through the API (cooperative, design 12.1).
    cancellable: bool = False
    # Fairness: at most this many running jobs of this kind per organization.
    max_running_per_org: int | None = None

    def __post_init__(self) -> None:
        if self.queue not in QUEUES:
            raise ValueError(f"unknown queue {self.queue!r}")
        if not 1 <= self.max_attempts <= 25:
            raise ValueError("max_attempts must be 1..25")
        if self.timeout_s >= self.lease_s:
            raise ValueError("timeout must be shorter than the lease (design 8.4)")
        if self.cancellable and not self.operation:
            raise ValueError("only an operation kind can be cancellable")
        if self.max_running_per_org is not None and self.max_running_per_org < 1:
            raise ValueError("max_running_per_org must be at least 1")

    def backoff(
        self,
        attempt: int,
        retry_after: float | None = None,
        rng: random.Random | None = None,
    ) -> float:
        """Exponential backoff with full jitter; ``retry_after`` is a floor."""
        ceiling = min(self.backoff_cap_s, self.backoff_base_s * 2 ** (attempt - 1))
        delay = (rng or random).uniform(0, ceiling)
        if retry_after is not None:
            delay = max(delay, min(retry_after, self.backoff_cap_s))
        return delay


REGISTRY: dict[str, JobKind] = {}


def job_kind(
    name: str, payload: type[JobPayload], **options: Any
) -> Callable[[Handler], Handler]:
    """Register ``handler`` as the kind ``name``."""

    def register(handler: Handler) -> Handler:
        if name in REGISTRY:
            raise ValueError(f"job kind {name!r} registered twice")
        REGISTRY[name] = JobKind(name=name, payload=payload, handler=handler, **options)
        return handler

    return register


class UnknownJobKind(LookupError):
    pass


def get_kind(name: str) -> JobKind:
    try:
        return REGISTRY[name]
    except KeyError:
        raise UnknownJobKind(name) from None
