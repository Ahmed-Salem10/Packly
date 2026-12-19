"""Phase 7.2: email delivery reliability.

Covers what Phase 3 did not: the sign-in code sender on the shared circuit
breaker (fail fast while open, transient versus permanent classification,
recovery), a fresh idempotency key per code, message tags, the staleness
guard for queued business email, delivery events that overtake the send
handler, ``email.suppressed`` and ``email.delivery_delayed``, and the
metrics that expose delivery failures without content.

No real provider is contacted: every HTTP exchange goes to
``httpx.MockTransport``.
"""

import json
import uuid

import httpx
import pytest
from sqlalchemy import text

from packly.core.metrics import EMAIL_OTP_FAILURES, EMAIL_WEBHOOK_EVENTS
from packly.core.redis import redis_client
from packly.modules.identity.email_sender import EmailDeliveryError, ResendEmailSender
from packly.runtime.email.models import EmailMessages
from packly.runtime.email.provider import (
    EMAIL_BREAKER,
    TAG_KIND,
    TAG_MESSAGE,
    OutgoingEmail,
    ResendEmailProvider,
    classify_status,
    tag_value,
)
from packly.runtime.email.service import EMAIL_MAX_SEND_AGE_HOURS
from tests.runtime import test_email
from tests.runtime.test_email import _email_worker, _post, _queue, _status
from tests.runtime.test_jobs import run_until_idle

engine = test_email.engine
committed = test_email.committed
webhook_secret = test_email.webhook_secret

pytestmark = pytest.mark.usefixtures("reset_email_breaker")

API_KEY = "re_FAKEkey_phase72_0123456789"  # fake, never sent anywhere
CODE = "482915"


def _metric(counter, **labels) -> float:
    """Current value of a counter child (0 if never incremented)."""
    return counter.value(**labels)


class Recorder:
    def __init__(self, status: int = 200, raise_error: Exception | None = None):
        self.requests: list[httpx.Request] = []
        self.status, self.raise_error = status, raise_error

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.raise_error is not None:
            raise self.raise_error
        return httpx.Response(self.status, json={"id": "re_123"})


def _sender(recorder: Recorder) -> ResendEmailSender:
    return ResendEmailSender(
        API_KEY, "Packly <no-reply@example.invalid>", httpx.MockTransport(recorder)
    )


# ───────────────────── classification and tags (no I/O) ─────────────────────
@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (429, "transient"),
        (500, "transient"),
        (502, "transient"),
        (503, "transient"),
        (400, "permanent"),
        (401, "permanent"),
        (403, "permanent"),
        (404, "permanent"),
        (422, "permanent"),
    ],
)
def test_status_classification(status, expected):
    assert classify_status(status) == expected


def test_tags_are_validated_and_sanitized():
    assert tag_value("order.updated") == "order_updated"
    with pytest.raises(ValueError):
        OutgoingEmail("a@example.invalid", "s", "t", "k", tags=(("bad name", "v"),))
    with pytest.raises(ValueError):
        OutgoingEmail("a@example.invalid", "s", "t", "k", tags=(("n", "a.b"),))
    provider = ResendEmailProvider(API_KEY, "Packly <no-reply@example.invalid>")
    payload = provider.payload(
        OutgoingEmail("a@example.invalid", "s", "t", "k", tags=((TAG_KIND, "otp"),))
    )
    assert payload["tags"] == [{"name": TAG_KIND, "value": "otp"}]
    assert "tags" not in provider.payload(OutgoingEmail("a@x.invalid", "s", "t", "k"))


# ───────────────────────── sign-in code sender ─────────────────────────
async def test_each_code_gets_a_fresh_idempotency_key_and_an_otp_tag():
    recorder = Recorder()
    sender = _sender(recorder)
    await sender.send_otp("user@example.invalid", CODE, 300)
    await sender.send_otp("user@example.invalid", "111222", 300)
    keys = [r.headers["idempotency-key"] for r in recorder.requests]
    assert len(set(keys)) == 2 and all(k.startswith("otp:") for k in keys)
    for request in recorder.requests:
        body = json.loads(request.content)
        assert body["tags"] == [{"name": TAG_KIND, "value": "otp"}]
        # The code is only in the message text, never in a header or tag.
        assert all(CODE not in v for v in request.headers.values())


async def test_open_breaker_fails_fast_without_calling_the_provider():
    for _ in range(EMAIL_BREAKER.threshold):
        await EMAIL_BREAKER.record(transient_failure=True)
    recorder = Recorder()
    before = _metric(EMAIL_OTP_FAILURES, classification="circuit_open")
    with pytest.raises(EmailDeliveryError, match="circuit open") as excinfo:
        await _sender(recorder).send_otp("user@example.invalid", CODE, 300)
    assert recorder.requests == []
    assert CODE not in str(excinfo.value) and API_KEY not in str(excinfo.value)
    assert _metric(EMAIL_OTP_FAILURES, classification="circuit_open") == before + 1


async def test_transient_otp_failures_open_the_shared_breaker():
    recorder = Recorder(status=503)
    sender = _sender(recorder)
    for _ in range(EMAIL_BREAKER.threshold):
        with pytest.raises(EmailDeliveryError, match=r"HTTP 503 \(transient\)"):
            await sender.send_otp("user@example.invalid", CODE, 300)
    calls = len(recorder.requests)
    with pytest.raises(EmailDeliveryError, match="circuit open"):
        await sender.send_otp("user@example.invalid", CODE, 300)
    assert len(recorder.requests) == calls  # no further provider call


async def test_network_failures_are_transient_and_feed_the_breaker():
    recorder = Recorder(raise_error=httpx.ConnectError("refused"))
    before = _metric(EMAIL_OTP_FAILURES, classification="transient")
    with pytest.raises(EmailDeliveryError, match="ConnectError"):
        await _sender(recorder).send_otp("user@example.invalid", CODE, 300)
    assert _metric(EMAIL_OTP_FAILURES, classification="transient") == before + 1
    assert await redis_client.hget("cb:email", "failures") == "1"


async def test_permanent_failures_never_open_the_breaker():
    recorder = Recorder(status=401)  # a wrong key is configuration, not outage
    sender = _sender(recorder)
    before = _metric(EMAIL_OTP_FAILURES, classification="permanent")
    for _ in range(EMAIL_BREAKER.threshold + 2):
        with pytest.raises(EmailDeliveryError, match=r"HTTP 401 \(permanent\)"):
            await sender.send_otp("user@example.invalid", CODE, 300)
    assert len(recorder.requests) == EMAIL_BREAKER.threshold + 2
    assert _metric(EMAIL_OTP_FAILURES, classification="permanent") == before + (
        EMAIL_BREAKER.threshold + 2
    )


async def test_breaker_recovers_after_the_cool_down_with_a_successful_probe():
    for _ in range(EMAIL_BREAKER.threshold):
        await EMAIL_BREAKER.record(transient_failure=True)
    # Simulate the end of the cool-down (Redis clock): open_until in the past.
    await redis_client.hset("cb:email", "open_until", 0)
    recorder = Recorder()
    await _sender(recorder).send_otp("user@example.invalid", CODE, 300)  # the probe
    assert len(recorder.requests) == 1
    await _sender(recorder).send_otp("user@example.invalid", CODE, 300)
    assert len(recorder.requests) == 2  # closed again


async def test_open_breaker_at_the_route_is_503_stores_no_code_and_allows_retry(
    client, monkeypatch
):
    from packly.modules.identity.utils.otp import email_subject, otp_keys

    recorder = Recorder()
    sender = _sender(recorder)
    from packly.main import app
    from packly.modules.identity.email_sender import get_email_sender

    app.dependency_overrides[get_email_sender] = lambda: sender
    try:
        for _ in range(EMAIL_BREAKER.threshold):
            await EMAIL_BREAKER.record(transient_failure=True)
        email = f"r{uuid.uuid4().hex[:8]}@example.com"
        response = await client.post(
            "/v1/auth/email/otp/request", json={"email": email}
        )
        assert response.status_code == 503
        assert response.json()["code"] == "email_unavailable"
        assert recorder.requests == []
        keys = otp_keys(email_subject(email))
        assert await redis_client.exists(keys.code) == 0  # nothing to guess
        await redis_client.delete(*EMAIL_BREAKER._keys)  # provider back
        retry = await client.post("/v1/auth/email/otp/request", json={"email": email})
        assert retry.status_code == 202, retry.text  # the cooldown was released
        assert len(recorder.requests) == 1
    finally:
        app.dependency_overrides.pop(get_email_sender, None)


# ───────────────────────── business email ─────────────────────────
async def test_a_stale_queued_message_is_never_sent(engine, committed):
    message_id = await _queue(committed)
    async with committed["sessions"]() as s, s.begin():
        await s.execute(
            text(
                "UPDATE email_messages SET created_at = now() - make_interval("
                "hours => :h) WHERE id = :i"
            ),
            {"h": EMAIL_MAX_SEND_AGE_HOURS + 1, "i": message_id},
        )
    await run_until_idle(_email_worker(engine))
    message = await _status(committed, message_id)
    assert (message.status, message.last_error_code) == ("cancelled", "expired")
    assert committed["provider"].sent == []


async def test_a_message_inside_the_age_limit_is_sent_with_its_tags(engine, committed):
    message_id = await _queue(committed)
    async with committed["sessions"]() as s, s.begin():
        await s.execute(
            text(
                "UPDATE email_messages SET created_at = now() - make_interval("
                "hours => :h) WHERE id = :i"
            ),
            {"h": EMAIL_MAX_SEND_AGE_HOURS - 1, "i": message_id},
        )
    await run_until_idle(_email_worker(engine))
    assert (await _status(committed, message_id)).status == "sent"
    [sent] = committed["provider"].sent
    assert dict(sent.tags) == {
        TAG_MESSAGE: str(message_id),
        TAG_KIND: "invitation_received",
    }


async def test_a_delivery_event_that_overtakes_the_sender_is_kept(
    engine, committed, client, db_session, webhook_secret
):
    message_id = await _queue(committed)
    # The provider accepted the message and its webhook arrives before the
    # send handler records "sent": found by its tag while still queued.
    response = await _post(
        client,
        {
            "type": "email.delivered",
            "data": {
                "email_id": "re_not_yet_recorded",
                "tags": {TAG_MESSAGE: str(message_id)},
            },
        },
    )
    assert response.status_code == 204
    assert await _seen(db_session, message_id) == "delivered"


async def test_handler_records_the_provider_id_after_an_early_event(
    engine, committed, monkeypatch
):
    """The guarded "sent" update loses the race; the provider id is still kept."""
    from packly.runtime.email import service as email_service

    message_id = await _queue(committed)
    provider = committed["provider"]
    real_send = provider.send

    async def send_then_event(message):
        result = await real_send(message)
        async with committed["sessions"]() as s, s.begin():
            await s.execute(
                text("UPDATE email_messages SET status = 'delivered' WHERE id = :i"),
                {"i": message_id},
            )
        return result

    monkeypatch.setattr(provider, "send", send_then_event)
    monkeypatch.setattr(email_service, "get_email_provider", lambda: provider)
    await run_until_idle(_email_worker(engine))
    message = await _status(committed, message_id)
    assert message.status == "delivered"
    assert message.provider_message_id == f"re_email:{message_id}"


# ───────────────────────── webhook events ─────────────────────────
# The webhook client shares ``db_session`` (one transaction, rolled back after
# the test), so its changes are read through that session.
async def _seen(db_session, message_id) -> str:
    return await db_session.scalar(
        text("SELECT status FROM email_messages WHERE id = :i"), {"i": message_id}
    )


async def test_email_suppressed_event_closes_the_message(
    engine, committed, client, db_session, webhook_secret
):
    message_id = await _queue(committed)
    await run_until_idle(_email_worker(engine))
    message = await _status(committed, message_id)
    before = _metric(
        EMAIL_WEBHOOK_EVENTS, event_type="email.suppressed", result="applied"
    )
    response = await _post(
        client,
        {
            "type": "email.suppressed",
            "data": {
                "email_id": message.provider_message_id,
                "suppressed": {"type": "OnAccountSuppressionList"},
            },
        },
    )
    assert response.status_code == 204
    assert await _seen(db_session, message_id) == "suppressed"
    after = _metric(
        EMAIL_WEBHOOK_EVENTS, event_type="email.suppressed", result="applied"
    )
    assert after == before + 1


async def test_delivery_delayed_is_counted_but_changes_nothing(
    engine, committed, client, db_session, webhook_secret
):
    message_id = await _queue(committed)
    await run_until_idle(_email_worker(engine))
    before = _metric(
        EMAIL_WEBHOOK_EVENTS, event_type="email.delivery_delayed", result="observed"
    )
    response = await _post(
        client,
        {
            "type": "email.delivery_delayed",
            "data": {"tags": {TAG_MESSAGE: str(message_id)}},
        },
    )
    assert response.status_code == 204
    assert await _seen(db_session, message_id) == "sent"
    assert (
        _metric(
            EMAIL_WEBHOOK_EVENTS, event_type="email.delivery_delayed", result="observed"
        )
        == before + 1
    )


async def test_a_malformed_tag_falls_back_to_the_provider_id(
    engine, committed, client, db_session, webhook_secret
):
    message_id = await _queue(committed)
    await run_until_idle(_email_worker(engine))
    message = await _status(committed, message_id)
    response = await _post(
        client,
        {
            "type": "email.delivered",
            "data": {
                "email_id": message.provider_message_id,
                "tags": {TAG_MESSAGE: "not-a-uuid'; DROP TABLE"},
            },
        },
    )
    assert response.status_code == 204
    assert await _seen(db_session, message_id) == "delivered"


async def test_a_duplicate_event_is_counted_once_as_applied(
    engine, committed, client, webhook_secret
):
    message_id = await _queue(committed)
    await run_until_idle(_email_worker(engine))
    event = {
        "type": "email.delivered",
        "data": {"tags": {TAG_MESSAGE: str(message_id)}},
    }
    applied = _metric(
        EMAIL_WEBHOOK_EVENTS, event_type="email.delivered", result="applied"
    )
    dup = _metric(
        EMAIL_WEBHOOK_EVENTS, event_type="email.delivered", result="duplicate"
    )
    event_id = f"msg_{uuid.uuid4().hex}"
    for _ in range(3):
        assert (await _post(client, event, event_id=event_id)).status_code == 204
    assert (
        _metric(EMAIL_WEBHOOK_EVENTS, event_type="email.delivered", result="applied")
        == applied + 1
    )
    assert (
        _metric(EMAIL_WEBHOOK_EVENTS, event_type="email.delivered", result="duplicate")
        == dup + 2
    )


async def test_unknown_event_types_use_a_bounded_metric_label(client, webhook_secret):
    before = _metric(EMAIL_WEBHOOK_EVENTS, event_type="other", result="ignored")
    response = await _post(client, {"type": "x" * 500, "data": {}})
    assert response.status_code == 204
    assert _metric(EMAIL_WEBHOOK_EVENTS, event_type="other", result="ignored") == (
        before + 1
    )


async def test_an_invalid_signature_is_counted_as_refused(client, webhook_secret):
    before = _metric(EMAIL_WEBHOOK_EVENTS, event_type="unknown", result="refused")
    body = json.dumps({"type": "email.delivered"}).encode()
    response = await client.post(
        "/v1/webhooks/resend",
        content=body,
        headers={"svix-id": "msg_x", "svix-timestamp": "1", "svix-signature": "v1,x"},
    )
    assert response.status_code == 401
    assert (
        _metric(EMAIL_WEBHOOK_EVENTS, event_type="unknown", result="refused")
        == before + 1
    )


def test_email_messages_model_has_no_address_column():
    """Delivery state never stores the address itself (only a hash)."""
    assert "to_address" not in EmailMessages.__table__.columns
