"""Prometheus text exposition (Phase 3, Step 3.3, design 10.3).

A small in-process registry instead of a dependency: counters, gauges and
histograms with fixed label names. Label VALUES are guarded: anything that
looks like an id, an email address, a long number or a free-form string is
replaced by ``"other"``, so tenant data, user data and unbounded cardinality
can never reach a scrape (design 10.3: no user ids, organization ids, emails
or paths with ids as labels).

Each process has its own registry; with several API processes, Prometheus
scrapes each process (or sums per job). Nothing here is shared state.
"""

import math
import re
import threading
from collections.abc import Iterable, Sequence

_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.:/{}-]{1,64}$")
_UUID = re.compile(
    r"[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}"
)
_LONG_NUMBER = re.compile(r"\d{5,}")
_HEX_ID = re.compile(r"[0-9a-fA-F]{16,}")
OTHER = "other"

DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 300)


def safe_label(value: object) -> str:
    """The label value, or ``other`` if it could carry data or explode
    cardinality."""
    text = str(value)
    if (
        not _SAFE_VALUE.match(text)
        or "@" in text
        or _UUID.search(text)
        or _LONG_NUMBER.search(text)
        or _HEX_ID.search(text)
    ):
        return OTHER
    return text


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _format(value: float) -> str:
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    return repr(float(value)) if not float(value).is_integer() else str(int(value))


class _Metric:
    kind = ""

    def __init__(self, name: str, help_text: str, labels: Sequence[str] = ()) -> None:
        if not _NAME.match(name) or not all(_NAME.match(label) for label in labels):
            raise ValueError(f"invalid metric or label name: {name}")
        self.name, self.help, self.labels = name, help_text, tuple(labels)
        self._lock = threading.Lock()

    def _key(self, labels: dict[str, object]) -> tuple[str, ...]:
        if set(labels) != set(self.labels):
            raise ValueError(f"{self.name} takes labels {self.labels}")
        return tuple(safe_label(labels[name]) for name in self.labels)

    def _label_text(self, key: tuple[str, ...], extra: str = "") -> str:
        parts = [f'{n}="{_escape(v)}"' for n, v in zip(self.labels, key, strict=True)]
        if extra:
            parts.append(extra)
        return "{" + ",".join(parts) + "}" if parts else ""

    def render(self) -> Iterable[str]:
        yield f"# HELP {self.name} {self.help}"
        yield f"# TYPE {self.name} {self.kind}"


class Counter(_Metric):
    kind = "counter"

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._values: dict[tuple[str, ...], float] = {}

    def inc(self, amount: float = 1.0, **labels: object) -> None:
        if amount < 0:
            raise ValueError("counters only increase")
        key = self._key(labels)
        with self._lock:
            self._values[key] = self._values.get(key, 0.0) + amount

    def value(self, **labels: object) -> float:
        return self._values.get(self._key(labels), 0.0)

    def render(self) -> Iterable[str]:
        yield from super().render()
        with self._lock:
            items = sorted(self._values.items())
        for key, value in items:
            yield f"{self.name}{self._label_text(key)} {_format(value)}"


class Gauge(_Metric):
    kind = "gauge"

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._values: dict[tuple[str, ...], float] = {}

    def set(self, value: float, **labels: object) -> None:
        key = self._key(labels)
        with self._lock:
            self._values[key] = float(value)

    def replace(self, samples: Iterable[tuple[dict[str, object], float]]) -> None:
        """Replace every series at once (sampled gauges: series that
        disappeared must not linger)."""
        fresh = {self._key(labels): float(value) for labels, value in samples}
        with self._lock:
            self._values = fresh

    def value(self, **labels: object) -> float | None:
        return self._values.get(self._key(labels))

    def render(self) -> Iterable[str]:
        yield from super().render()
        with self._lock:
            items = sorted(self._values.items())
        for key, value in items:
            yield f"{self.name}{self._label_text(key)} {_format(value)}"


class Histogram(_Metric):
    kind = "histogram"

    def __init__(
        self, *args, buckets: Sequence[float] = DEFAULT_BUCKETS, **kwargs
    ) -> None:
        super().__init__(*args, **kwargs)
        self.buckets = tuple(sorted(buckets))
        self._data: dict[tuple[str, ...], tuple[list[int], float, int]] = {}

    def observe(self, value: float, **labels: object) -> None:
        key = self._key(labels)
        with self._lock:
            counts, total, n = self._data.get(key, ([0] * len(self.buckets), 0.0, 0))
            for i, bound in enumerate(self.buckets):
                if value <= bound:
                    counts[i] += 1
            self._data[key] = (counts, total + value, n + 1)

    def count(self, **labels: object) -> int:
        entry = self._data.get(self._key(labels))
        return entry[2] if entry else 0

    def render(self) -> Iterable[str]:
        yield from super().render()
        with self._lock:
            items = sorted((k, (list(c), s, n)) for k, (c, s, n) in self._data.items())
        for key, (counts, total, n) in items:
            for bound, count in zip(self.buckets, counts, strict=True):
                le = f'le="{_format(bound)}"'
                yield f"{self.name}_bucket{self._label_text(key, le)} {count}"
            inf = 'le="+Inf"'
            yield f"{self.name}_bucket{self._label_text(key, inf)} {n}"
            yield f"{self.name}_sum{self._label_text(key)} {_format(total)}"
            yield f"{self.name}_count{self._label_text(key)} {n}"


class Registry:
    def __init__(self) -> None:
        self._metrics: dict[str, _Metric] = {}

    def register(self, metric: _Metric) -> _Metric:
        if metric.name in self._metrics:
            raise ValueError(f"metric {metric.name} registered twice")
        self._metrics[metric.name] = metric
        return metric

    def render(self) -> str:
        lines: list[str] = []
        for metric in self._metrics.values():
            lines.extend(metric.render())
        return "\n".join(lines) + "\n"


REGISTRY = Registry()


def counter(name: str, help_text: str, labels: Sequence[str] = ()) -> Counter:
    return REGISTRY.register(Counter(name, help_text, labels))  # type: ignore[return-value]


def gauge(name: str, help_text: str, labels: Sequence[str] = ()) -> Gauge:
    return REGISTRY.register(Gauge(name, help_text, labels))  # type: ignore[return-value]


def histogram(
    name: str, help_text: str, labels: Sequence[str] = (), **kwargs
) -> Histogram:
    return REGISTRY.register(Histogram(name, help_text, labels, **kwargs))  # type: ignore[return-value]


# ───────────────────────── the platform's metrics ─────────────────────────
HTTP_REQUESTS = counter(
    "http_requests_total", "HTTP requests.", ("method", "route", "status_class")
)
HTTP_DURATION = histogram(
    "http_request_duration_seconds", "HTTP request duration.", ("method", "route")
)
JOBS_ENQUEUED = counter(
    "jobs_enqueued_total",
    "Jobs passed to enqueue() (counted before the caller's commit).",
    ("kind", "queue"),
)
JOBS_FINISHED = counter(
    "jobs_finished_total",
    "Job attempts finished, by outcome (succeeded, retried, dead, cancelled, released, discarded).",
    ("kind", "outcome"),
)
JOB_DURATION = histogram("job_duration_seconds", "Handler run time.", ("kind",))
JOBS_REAPED = counter("jobs_reaped_total", "Expired leases reclaimed.", ())
JOBS_BY_STATE = gauge(
    "jobs", "Jobs by queue, kind and state (sampled).", ("queue", "kind", "status")
)
JOBS_OLDEST_QUEUED = gauge(
    "jobs_oldest_queued_age_seconds",
    "Age of the oldest due queued job (sampled).",
    ("queue",),
)
# Phase 4, Step 4.5: the verification queue (technical design 12).
VERIFICATION_OPEN = gauge(
    "packly_verification_open_requests", "Open verification requests.", ("kind",)
)
VERIFICATION_OLDEST = gauge(
    "packly_verification_oldest_open_seconds",
    "Age of the oldest open verification request (0 when none).",
    (),
)
WORKERS_LIVE = gauge("workers_live", "Workers with a recent heartbeat (sampled).", ())
WORKER_HEARTBEAT_AGE = gauge(
    "worker_heartbeat_max_age_seconds",
    "Oldest heartbeat age among running workers (sampled).",
    (),
)
EMAIL_SEND = counter("email_send_total", "Email send attempts.", ("kind", "outcome"))
# Phase 7.2: sign-in code failures by class (transient, permanent,
# circuit_open). A permanent spike means configuration (key, sender domain).
EMAIL_OTP_FAILURES = counter(
    "email_otp_failures_total",
    "Sign-in code emails not handed to the provider, by classification.",
    ("classification",),
)
# Delivery webhook events processed, by event type and result.
EMAIL_WEBHOOK_EVENTS = counter(
    "email_webhook_events_total",
    "Signed delivery webhook events, by type and result.",
    ("event_type", "result"),
)
PROVIDER_CALLS = counter(
    "provider_calls_total", "External provider calls.", ("provider", "outcome")
)
PROVIDER_DURATION = histogram(
    "provider_call_duration_seconds", "External provider call duration.", ("provider",)
)
CIRCUIT_OPEN = gauge(
    "circuit_breaker_open", "1 while a provider's breaker refuses calls.", ("provider",)
)
RATE_LIMITED = counter(
    "rate_limited_total", "Requests refused by a limiter.", ("limiter",)
)
