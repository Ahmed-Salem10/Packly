"""Redis at its memory limit with ``noeviction`` (deploy/selfhosted).

Production Redis runs with ``--maxmemory 256mb --maxmemory-policy noeviction``
(deploy/selfhosted/compose.datastores.yml). When it is full it keeps every key
and refuses each write with an ``OOM`` error. Redis holds only security state:
sign-in codes, cooldowns, attempt counters, rate-limit windows and the email
circuit breaker. So "full" must mean "refused" (fail closed), never "a counter
silently disappeared" (which an eviction policy would allow).

These tests use the REAL test Redis, switched to a 1-byte limit with
noeviction during each test and restored afterwards. No mocks: the error is
the server's own ``OOM`` reply.

What Redis 7 really does, and what these tests pin:

* a plain write is refused;
* a Lua script is refused at its first memory-growing write. Once a script
  HAS written (for example ``ZREMRANGEBYSCORE``, which frees memory), Redis
  lets it finish, so a script never stops half-way. The sliding-window
  limiter therefore keeps counting and enforcing at the limit;
* the sign-in code check's first write is the wrong-guess counter. When
  Redis is full a wrong guess is refused (503) and NOT counted. In
  production the route limiter (``@limiter.limit``, also Redis) refuses
  first, so verification is closed before the check runs; the last test
  proves that with the limiter on.
"""

import uuid

import httpx
import pytest
from fastapi import Depends, FastAPI
from redis.exceptions import RedisError, ResponseError

from packly.core import protection
from packly.core.errors import register_exception_handlers
from packly.core.ratelimit import ip_flood_limit, limiter
from packly.core.redis import redis_client
from packly.main import app
from packly.modules.identity.email_sender import get_email_sender
from packly.modules.identity.utils.otp import email_subject, otp_keys

REQUEST = "/v1/auth/email/otp/request"
VERIFY = "/v1/auth/email/otp/verify"
PROBE = f"noeviction:probe:{uuid.uuid4().hex}"


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send_otp(self, to: str, code: str, ttl_seconds: int) -> None:
        self.sent.append((to, code))


@pytest.fixture
async def fill_redis():
    """Call it to make the test Redis behave like production Redis at its
    maxmemory (noeviction); the previous limits are restored afterwards."""
    before = await redis_client.config_get("maxmemory*")
    limit = before["maxmemory"]
    if limit == "1":  # a previous run died inside this fixture
        limit = "0"

    async def fill() -> None:
        await redis_client.config_set("maxmemory-policy", "noeviction")
        await redis_client.config_set("maxmemory", "1")

    try:
        yield fill
    finally:
        await redis_client.config_set("maxmemory", limit)
        await redis_client.config_set("maxmemory-policy", before["maxmemory-policy"])
        await redis_client.delete(PROBE)


@pytest.fixture
async def redis_full(fill_redis):
    await redis_client.set(PROBE, "kept", ex=300)
    await fill_redis()


@pytest.fixture
def sender():
    fake = RecordingSender()
    app.dependency_overrides[get_email_sender] = lambda: fake
    return fake


@pytest.fixture
def limits_on():
    previous = limiter.enabled
    limiter.enabled = True
    yield
    limiter.enabled = previous


def _app(dependency) -> FastAPI:
    target = FastAPI()
    register_exception_handlers(target)

    @target.post("/t", dependencies=[Depends(dependency)])
    async def handler():
        return {"ok": True}

    return target


async def _post_once(target: FastAPI) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=target), base_url="http://t"
    ) as client:
        return await client.post("/t")


async def test_full_redis_refuses_writes_and_evicts_nothing(redis_full):
    # redis-py turns the "OOM ..." reply into OutOfMemoryError (a ResponseError).
    with pytest.raises(ResponseError, match="used memory > 'maxmemory'"):
        await redis_client.set(f"noeviction:new:{uuid.uuid4().hex}", "x")
    # noeviction: what was stored stays stored.
    assert await redis_client.get(PROBE) == "kept"
    assert (await redis_client.config_get("maxmemory-policy"))[
        "maxmemory-policy"
    ] == "noeviction"


async def test_sign_in_code_request_fails_closed(client, sender, redis_full):
    email = f"full-{uuid.uuid4().hex[:10]}@example.com"
    r = await client.post(REQUEST, json={"email": email})
    assert r.status_code == 503
    assert r.json()["code"] == "otp_unavailable"
    assert sender.sent == []  # no code goes out that could not be stored


def _wrong(code: str) -> str:
    return "000000" if code != "000000" else "111111"


async def _forget(email: str) -> None:
    keys = otp_keys(email_subject(email))
    await redis_client.delete(keys.code, keys.cooldown, keys.sends_hour, keys.sends_day)


async def _attempts(email: str) -> str | None:
    value = await redis_client.hget(otp_keys(email_subject(email)).code, "a")
    return value.decode() if isinstance(value, bytes) else value


async def test_wrong_guess_is_refused_not_evaluated_when_full(
    client, sender, fill_redis
):
    email = f"full-{uuid.uuid4().hex[:10]}@example.com"
    assert (await client.post(REQUEST, json={"email": email})).status_code == 202
    code = sender.sent[-1][1]
    await fill_redis()

    for _ in range(3):
        r = await client.post(VERIFY, json={"email": email, "code": _wrong(code)})
        assert r.status_code == 503, r.status_code
        assert "access_token" not in r.text
    # Refused before counting: the budget is untouched, not spent or reset.
    assert await _attempts(email) == "0"
    await _forget(email)


async def test_verification_is_closed_by_the_route_limiter_when_full(
    internal_client, sender, fill_redis
):
    """Production keeps the route limiter on: with Redis full, every
    verification (right or wrong code) is refused before the code check."""
    email = f"full-{uuid.uuid4().hex[:10]}@example.com"
    assert (
        await internal_client.post(REQUEST, json={"email": email})
    ).status_code == 202
    code = sender.sent[-1][1]
    await fill_redis()
    previous = limiter.enabled
    limiter.enabled = True
    try:
        for candidate in (_wrong(code), _wrong(code), code):
            r = await internal_client.post(
                VERIFY, json={"email": email, "code": candidate}
            )
            assert r.status_code in (500, 503), r.status_code
            assert "access_token" not in r.text
    finally:
        limiter.enabled = previous
    assert await _attempts(email) == "0"
    await _forget(email)


async def test_sliding_window_limiter_still_enforces_when_full(redis_full, limits_on):
    """It writes first with ZREMRANGEBYSCORE, so Redis lets the script finish:
    the limit keeps counting and refusing (memory overshoots by one entry)."""
    scope = f"full{uuid.uuid4().hex[:8]}"
    target = _app(protection.async_ip_limit(2, 60, scope=scope))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=target), base_url="http://t"
    ) as http:
        codes = [(await http.post("/t")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    await redis_client.delete(f"rl:{scope}:127.0.0.1")


async def test_flood_limit_fails_closed(redis_full, limits_on):
    scope = f"full{uuid.uuid4().hex[:8]}"
    response = await _post_once(_app(ip_flood_limit("30/minute", scope=scope)))
    assert response.status_code == 503


async def test_route_rate_limit_fails_closed_before_the_endpoint_runs(
    internal_client, sender, limits_on, redis_full
):
    """slowapi's route decorator (``@limiter.limit``) does not catch Redis
    errors, so the request ends in the app's generic 500 BEFORE the endpoint
    body runs: closed, though not the 503 the other limiters answer."""
    email = f"full-{uuid.uuid4().hex[:10]}@example.com"
    r = await internal_client.post(REQUEST, json={"email": email})
    assert r.status_code in (500, 503), r.status_code
    assert sender.sent == []


async def test_the_limit_is_restored_after_each_test():
    config = await redis_client.config_get("maxmemory")
    assert config["maxmemory"] != "1"
    try:
        await redis_client.set(PROBE, "writable", ex=5)
    except RedisError as error:  # pragma: no cover - only if the fixture leaked
        pytest.fail(f"test Redis left read-only: {type(error).__name__}")
    finally:
        await redis_client.delete(PROBE)
