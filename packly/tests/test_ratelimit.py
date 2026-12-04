"""Rate-limiter Redis storage: bounded socket timeouts.

DB-free. Uses only public APIs: slowapi's ``Limiter.limiter`` property, limits'
``RateLimiter.storage`` / ``RedisStorage.get_connection()`` and redis-py's
connection-pool settings. No Redis server is needed: the black-hole test uses a
local socket that completes the TCP handshake (kernel backlog) but never
answers.

The limiter stays SYNCHRONOUS: a check still blocks the event loop, up to the
socket timeout. These tests prove the bound, not non-blocking behaviour.
"""

import socket
import time
from typing import Any

import pytest
import redis
from limits import parse
from limits.strategies import MovingWindowRateLimiter

from packly.core import ratelimit
from packly.core.ratelimit import REDIS_STORAGE_OPTIONS, build_limiter, limiter

TIMEOUT_KEYS = ("socket_connect_timeout", "socket_timeout")


def connection_kwargs(lim) -> dict[str, Any]:
    return lim.limiter.storage.get_connection().connection_pool.connection_kwargs


def test_timeouts_are_explicit_and_conservative():
    for key in TIMEOUT_KEYS:
        assert 0 < REDIS_STORAGE_OPTIONS[key] <= 2


def test_application_limiter_storage_has_the_timeouts():
    kwargs = connection_kwargs(limiter)
    for key in TIMEOUT_KEYS:
        assert kwargs[key] == REDIS_STORAGE_OPTIONS[key]


def test_the_application_and_router_use_this_limiter():
    """The configured instance is the one the running application uses.

    ``app.state.limiter`` is what slowapi's exception handling reads; the
    identity router's ``@limiter.limit`` decorators are bound to the module
    name ``limiter`` when the router is imported.
    """
    import packly.modules.identity.router as identity_router
    from packly.main import app

    assert app.state.limiter is ratelimit.limiter
    assert identity_router.limiter is ratelimit.limiter

    kwargs = connection_kwargs(app.state.limiter)
    assert kwargs["socket_connect_timeout"] == 1.0
    assert kwargs["socket_timeout"] == 1.0


def test_application_limiter_keeps_its_strategy_and_storage():
    assert isinstance(limiter.limiter, MovingWindowRateLimiter)  # "moving-window"
    assert type(limiter.limiter.storage).__name__ == "RedisStorage"


def test_options_are_passed_to_redis_from_url(monkeypatch):
    """The documented path: storage_options -> limits RedisStorage -> from_url."""
    calls: list[tuple[str, dict[str, Any]]] = []
    real_from_url = redis.from_url

    def recording_from_url(url: str, **kwargs: Any):
        calls.append((url, kwargs))
        return real_from_url(url, **kwargs)

    monkeypatch.setattr(redis, "from_url", recording_from_url)
    build_limiter("redis://127.0.0.1:1/0")  # no connection is opened here

    assert len(calls) == 1
    for key in TIMEOUT_KEYS:
        assert calls[0][1][key] == REDIS_STORAGE_OPTIONS[key]


def test_build_limiter_does_not_share_the_options_dict(monkeypatch):
    before = dict(REDIS_STORAGE_OPTIONS)
    lim = build_limiter("redis://127.0.0.1:1/0")
    connection_kwargs(lim)["socket_timeout"] = 99
    assert before == REDIS_STORAGE_OPTIONS


@pytest.fixture
def black_hole_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(64)  # never accept(): connects succeed, nothing ever answers
    yield sock.getsockname()[1]
    sock.close()


def test_a_hung_redis_blocks_a_check_only_up_to_the_timeout(
    black_hole_port, monkeypatch
):
    monkeypatch.setitem(ratelimit.REDIS_STORAGE_OPTIONS, "socket_timeout", 0.3)
    lim = build_limiter(f"redis://127.0.0.1:{black_hole_port}/0")

    started = time.perf_counter()
    with pytest.raises(redis.exceptions.TimeoutError):
        lim.limiter.hit(parse("3/minute"), "black-hole")
    elapsed = time.perf_counter() - started

    # Bounded (no hang) but blocking for about the timeout: no retry multiplier.
    assert 0.25 <= elapsed < 1.5
