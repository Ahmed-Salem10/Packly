"""Phase 3, Step 3.4: email pipeline, provider and webhook."""

import base64
import json
import time
import uuid

import httpx
import pytest
from sqlalchemy import select, text

from packly.core.config import get_settings
from packly.runtime.email import service as email_service
from packly.runtime.email import webhook as webhook_module
from packly.runtime.email.models import EmailMessages, EmailSuppressions
from packly.runtime.email.provider import (
    OutgoingEmail,
    PermanentEmailError,
    ResendEmailProvider,
    TransientEmailError,
)
from packly.runtime.email.service import address_hash, queue_email
from packly.runtime.email.signing import InvalidSignature, decode_secret, sign, verify
from packly.runtime.jobs.models import Jobs
from packly.runtime.jobs.worker import Worker
from tests.runtime import test_jobs
from tests.runtime.test_jobs import sessions_for

engine = test_jobs.engine

KEY = b"k" * 32
SECRET = "whsec_" + base64.b64encode(KEY).decode()


# ───────────────────────── signature verification ─────────────────────────
def _headers(
    body: bytes, *, ts: int | None = None, event_id: str = "msg_1", key: bytes = KEY
):
    ts = int(time.time()) if ts is None else ts
    return {
        "svix-id": event_id,
        "svix-timestamp": str(ts),
        "svix-signature": "v1," + sign(key, event_id, str(ts), body),
    }


def test_valid_signature_returns_the_event_id():
    body = b'{"type":"email.delivered"}'
    assert verify(KEY, _headers(body), body) == "msg_1"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda h, b: (h, b + b" "),  # body changed
        lambda h, b: ({**h, "svix-id": "msg_2"}, b),  # id changed
        lambda h, b: ({**h, "svix-timestamp": str(int(time.time()) - 301)}, b),
        lambda h, b: ({**h, "svix-timestamp": str(int(time.time()) + 301)}, b),
        lambda h, b: ({**h, "svix-signature": ""}, b),
        lambda h, b: ({k: v for k, v in h.items() if k != "svix-id"}, b),
        lambda h, b: (
            {**h, "svix-signature": h["svix-signature"].replace("v1,", "v2,")},
            b,
        ),
        lambda h, b: ({**h, "svix-timestamp": "1e9"}, b),
    ],
)
def test_tampered_or_stale_requests_are_refused(mutate):
    body = b'{"type":"email.delivered"}'
    headers, body2 = mutate(_headers(body), body)
    with pytest.raises(InvalidSignature):
        verify(KEY, headers, body2)


def test_wrong_secret_is_refused():
    body = b"{}"
    with pytest.raises(InvalidSignature):
        verify(KEY, _headers(body, key=b"x" * 32), body)


def test_rotation_accepts_any_listed_v1_signature():
    body = b"{}"
    good = _headers(body)
    headers = {**good, "svix-signature": "v1,AAAA " + good["svix-signature"]}
    assert verify(KEY, headers, body) == "msg_1"


@pytest.mark.parametrize(
    "secret", ["whsec_not-base64!", "whsec_" + base64.b64encode(b"short").decode(), ""]
)
def test_invalid_secrets_are_rejected(secret):
    with pytest.raises(ValueError):
        decode_secret(secret)


def test_settings_refuse_a_malformed_webhook_secret():
    from packly.core.config import ConfigError, Settings

    with pytest.raises(ConfigError, match="RESEND_WEBHOOK_SECRET"):
        Settings(resend_webhook_secret="nope")  # type: ignore[call-arg]


# ───────────────────────── webhook endpoint ─────────────────────────
@pytest.fixture
def webhook_secret(monkeypatch):
    settings = get_settings().model_copy(update={"resend_webhook_secret": _secret()})
    monkeypatch.setattr(webhook_module, "get_settings", lambda: settings)


def _secret():
    from pydantic import SecretStr

    return SecretStr(SECRET)


async def _message(
    db_session, user_id, status="sent", provider_id=None
) -> EmailMessages:
    message = EmailMessages(
        kind="invitation.received",
        to_user_id=user_id,
        status=status,
        provider_message_id=provider_id or f"re_{uuid.uuid4().hex}",
        to_address_hash=address_hash(f"{uuid.uuid4().hex}@example.com"),
        context={"organization_name": "Org", "role": "member"},
    )
    db_session.add(message)
    await db_session.flush()
    return message


async def _post(client, event: dict, *, event_id: str | None = None, headers=None):
    body = json.dumps(event).encode()
    return await client.post(
        "/v1/webhooks/resend",
        content=body,
        headers=headers
        or _headers(body, event_id=event_id or f"msg_{uuid.uuid4().hex}"),
    )


async def test_webhook_is_off_without_a_secret(client):
    assert (await _post(client, {"type": "email.delivered"})).status_code == 404


async def test_unsigned_webhook_changes_nothing(
    client, db_session, make_user, webhook_secret
):
    user = await make_user()
    message = await _message(db_session, user.id)
    body = json.dumps(
        {"type": "email.bounced", "data": {"email_id": message.provider_message_id}}
    ).encode()
    forged = _headers(body, key=b"attacker-key-attacker-key-000000")
    response = await client.post("/v1/webhooks/resend", content=body, headers=forged)
    assert response.status_code == 401
    assert response.json()["code"] == "webhook_signature_invalid"
    await db_session.refresh(message)
    assert message.status == "sent"
    assert (
        await db_session.scalar(
            select(EmailSuppressions).where(
                EmailSuppressions.address_hash == message.to_address_hash
            )
        )
        is None
    )


async def test_delivered_then_bounced_with_suppression_and_dedupe(
    client, db_session, make_user, webhook_secret
):
    user = await make_user()
    message = await _message(db_session, user.id)
    pid = message.provider_message_id
    assert (
        await _post(client, {"type": "email.delivered", "data": {"email_id": pid}})
    ).status_code == 204
    await db_session.refresh(message)
    assert message.status == "delivered" and message.last_error_code is None

    event = {
        "type": "email.bounced",
        "data": {
            "email_id": pid,
            "to": ["x@example.com"],
            "bounce": {"type": "Permanent"},
        },
    }
    assert (await _post(client, event, event_id="msg_bounce")).status_code == 204
    await db_session.refresh(message)
    assert message.status == "bounced"
    hashes = set(
        (await db_session.scalars(select(EmailSuppressions.address_hash))).all()
    )
    assert {message.to_address_hash, address_hash("x@example.com")} <= hashes

    # A replayed delivery of the same event id is ignored; a late 'delivered'
    # never downgrades a bounce.
    assert (await _post(client, event, event_id="msg_bounce")).status_code == 204
    assert (
        await _post(client, {"type": "email.delivered", "data": {"email_id": pid}})
    ).status_code == 204
    await db_session.refresh(message)
    assert message.status == "bounced"


async def test_soft_bounce_does_not_suppress(
    client, db_session, make_user, webhook_secret
):
    user = await make_user()
    message = await _message(db_session, user.id)
    event = {
        "type": "email.bounced",
        "data": {
            "email_id": message.provider_message_id,
            "bounce": {"type": "Temporary"},
        },
    }
    assert (await _post(client, event)).status_code == 204
    assert (
        await db_session.scalar(
            select(EmailSuppressions).where(
                EmailSuppressions.address_hash == message.to_address_hash
            )
        )
        is None
    )


async def test_signed_garbage_is_a_400_and_unknown_events_are_ignored(
    client, webhook_secret
):
    body = b"not json"
    response = await client.post(
        "/v1/webhooks/resend", content=body, headers=_headers(body)
    )
    assert response.status_code == 400
    assert (
        await _post(client, {"type": "contact.created", "data": {}})
    ).status_code == 204


async def test_webhook_is_not_behind_csrf(bare_client, webhook_secret):
    body = json.dumps({"type": "email.sent", "data": {}}).encode()
    response = await bare_client.post(
        "/v1/webhooks/resend", content=body, headers=_headers(body)
    )
    assert response.status_code == 204


# ───────────────────────── provider classification ─────────────────────────
def _provider(handler) -> ResendEmailProvider:
    return ResendEmailProvider(
        "re_test_key", "Packly <no-reply@example.com>", httpx.MockTransport(handler)
    )


MESSAGE = OutgoingEmail("to@example.com", "s", "t", "email:1")


async def test_provider_sends_the_idempotency_key_and_returns_the_id():
    seen = {}

    def handler(request: httpx.Request):
        seen.update(request.headers)
        return httpx.Response(200, json={"id": "re_123"})

    assert await _provider(handler).send(MESSAGE) == "re_123"
    assert seen["idempotency-key"] == "email:1"


@pytest.mark.parametrize(
    ("response", "error", "code"),
    [
        (
            httpx.Response(429, headers={"retry-after": "7"}),
            TransientEmailError,
            "provider_429",
        ),
        (httpx.Response(503), TransientEmailError, "provider_503"),
        (
            httpx.Response(409, json={"name": "concurrent_idempotent_requests"}),
            TransientEmailError,
            "provider_idempotency_busy",
        ),
        (
            httpx.Response(409, json={"name": "invalid_idempotent_request"}),
            PermanentEmailError,
            "provider_idempotency_conflict",
        ),
        (
            httpx.Response(422, json={"message": "secret provider text"}),
            PermanentEmailError,
            "provider_422",
        ),
        (
            httpx.Response(200, json={"nope": 1}),
            PermanentEmailError,
            "provider_bad_response",
        ),
    ],
)
async def test_provider_failures_are_classified(response, error, code):
    with pytest.raises(error) as raised:
        await _provider(lambda _r: response).send(MESSAGE)
    assert raised.value.code == code
    assert "secret provider text" not in str(raised.value)


async def test_provider_network_errors_are_transient():
    def handler(_r):
        raise httpx.ConnectError("boom re_test_key")

    with pytest.raises(TransientEmailError) as raised:
        await _provider(handler).send(MESSAGE)
    assert "re_test_key" not in str(raised.value)
    assert "re_test_key" not in repr(_provider(handler))


# ───────────────────────── send handler (committed rows) ─────────────────────────
class FakeProvider:
    name = "fake"

    def __init__(self, failures: list[Exception] | None = None) -> None:
        self.sent: list[OutgoingEmail] = []
        self.failures = failures or []

    async def send(self, message: OutgoingEmail) -> str:
        if self.failures:
            raise self.failures.pop(0)
        self.sent.append(message)
        return f"re_{message.idempotency_key}"  # replay returns the same id


@pytest.fixture
async def committed(engine, monkeypatch):
    """A committed user and cleanup of everything the handler writes."""
    sessions = sessions_for(engine)
    user_id = uuid.uuid4()
    email = f"e{uuid.uuid4().hex[:10]}@example.com"
    async with sessions() as s, s.begin():
        await s.execute(
            text(
                "INSERT INTO users (id, name, email, created_at, updated_at)"
                " VALUES (:i, 'Mona', :e, now(), now())"
            ),
            {"i": user_id, "e": email},
        )
    provider = FakeProvider()
    monkeypatch.setattr(email_service, "get_email_provider", lambda: provider)
    from packly.core.redis import redis_client

    breaker_keys = email_service.EMAIL_BREAKER._keys
    await redis_client.delete(*breaker_keys)  # the breaker is shared state
    yield {
        "user_id": user_id,
        "email": email,
        "provider": provider,
        "sessions": sessions,
    }
    await redis_client.delete(*breaker_keys)
    async with sessions() as s, s.begin():
        await s.execute(
            text(
                "DELETE FROM email_messages WHERE to_user_id = :i OR to_user_id IS NULL"
            ),
            {"i": user_id},
        )
        await s.execute(
            text("DELETE FROM email_suppressions WHERE address_hash = :h"),
            {"h": address_hash(email)},
        )
        await s.execute(text("DELETE FROM users WHERE id = :i"), {"i": user_id})


def _email_worker(engine) -> Worker:
    from packly.runtime.jobs.registry import REGISTRY

    return Worker(
        engine,
        queues=("email",),
        kinds={"email.send": REGISTRY["email.send"]},
        poll_interval_s=0.05,
    )


async def _queue(committed, kind="invitation.received", context=None) -> uuid.UUID:
    async with committed["sessions"]() as s, s.begin():
        return await queue_email(
            s,
            kind,
            to_user_id=committed["user_id"],
            context=context
            or {"organization_name": "Acme Packaging", "role": "member"},
        )


async def _status(committed, message_id) -> EmailMessages:
    async with committed["sessions"]() as s:
        message = await s.get(EmailMessages, message_id)
    assert message is not None
    return message


async def test_queued_email_is_sent_once_with_a_stable_key(engine, committed):
    message_id = await _queue(committed)
    await test_jobs.run_until_idle(_email_worker(engine))
    message = await _status(committed, message_id)
    assert (
        message.status == "sent"
        and message.provider_message_id == f"re_email:{message_id}"
    )
    assert message.to_address_hash == address_hash(committed["email"])
    [sent] = committed["provider"].sent
    assert (
        sent.to == committed["email"] and sent.idempotency_key == f"email:{message_id}"
    )
    assert "Acme Packaging" in sent.subject and "Mona" in sent.text


async def test_rolled_back_business_change_sends_nothing(engine, committed):
    async with committed["sessions"]() as s, s.begin():
        await queue_email(
            s,
            "invitation.received",
            to_user_id=committed["user_id"],
            context={"organization_name": "X", "role": "member"},
        )
        await s.rollback()
    await test_jobs.run_until_idle(_email_worker(engine))
    assert committed["provider"].sent == []


async def test_transient_failure_retries_with_the_same_content(engine, committed):
    committed["provider"].failures = [TransientEmailError("provider_503", 0)]
    message_id = await _queue(committed)
    w = _email_worker(engine)
    await w.run_once()
    await w.wait_idle()
    async with committed["sessions"]() as s, s.begin():
        await s.execute(
            text("UPDATE jobs SET run_at = now() WHERE kind = 'email.send'")
        )
    await test_jobs.run_until_idle(w)
    assert (await _status(committed, message_id)).status == "sent"
    assert len(committed["provider"].sent) == 1


async def test_a_rerun_after_send_does_not_send_twice(engine, committed):
    """At-least-once: the job runs again after a successful send."""
    message_id = await _queue(committed)
    await test_jobs.run_until_idle(_email_worker(engine))
    async with committed["sessions"]() as s, s.begin():
        await s.execute(
            text(
                "UPDATE jobs SET status='queued', attempts=0, finished_at=NULL WHERE kind='email.send'"
            )
        )
    await test_jobs.run_until_idle(_email_worker(engine))
    assert len(committed["provider"].sent) == 1
    assert (await _status(committed, message_id)).status == "sent"


async def test_permanent_failure_marks_the_message_failed(engine, committed):
    committed["provider"].failures = [PermanentEmailError("provider_422")]
    message_id = await _queue(committed)
    await test_jobs.run_until_idle(_email_worker(engine))
    message = await _status(committed, message_id)
    assert (message.status, message.last_error_code) == ("failed", "provider_422")
    async with committed["sessions"]() as s:
        assert (
            await s.scalar(select(Jobs.status).where(Jobs.kind == "email.send"))
            == "dead"
        )


async def test_suppressed_address_is_not_sent(engine, committed):
    async with committed["sessions"]() as s, s.begin():
        s.add(
            EmailSuppressions(
                address_hash=address_hash(committed["email"]), reason="bounce"
            )
        )
    message_id = await _queue(committed)
    await test_jobs.run_until_idle(_email_worker(engine))
    assert (await _status(committed, message_id)).status == "suppressed"
    assert committed["provider"].sent == []


async def test_deleted_recipient_gets_nothing(engine, committed):
    message_id = await _queue(committed)
    async with committed["sessions"]() as s, s.begin():
        await s.execute(
            text("UPDATE email_messages SET to_user_id = NULL WHERE id = :i"),
            {"i": message_id},
        )
    await test_jobs.run_until_idle(_email_worker(engine))
    assert (await _status(committed, message_id)).status == "cancelled"
    assert committed["provider"].sent == []


async def test_template_context_is_exact_and_single_line():
    from packly.runtime.email.templates import TEMPLATES

    subject, _body = TEMPLATES["invitation.received"].render(
        {"organization_name": "Evil\r\nBcc: x@example.com", "role": "member"}, "Mona"
    )
    assert "\r" not in subject and "\n" not in subject
    with pytest.raises(ValueError):
        await queue_email(
            None,
            "invitation.received",
            to_user_id=uuid.uuid4(),  # type: ignore[arg-type]
            context={
                "organization_name": "X",
                "role": "member",
                "email": "x@example.com",
            },
        )


async def test_email_job_payload_carries_only_the_message_id(engine, committed):
    message_id = await _queue(committed)
    async with committed["sessions"]() as s:
        payload = await s.scalar(select(Jobs.payload).where(Jobs.kind == "email.send"))
    assert payload == {"message_id": str(message_id)}
    assert committed["email"] not in json.dumps(payload)


async def test_opted_out_category_is_not_sent_but_security_mail_is(engine, committed):
    async with committed["sessions"]() as s, s.begin():
        await s.execute(
            text(
                "INSERT INTO notification_preferences (user_id, category, email_enabled)"
                " VALUES (:u, 'invitations', false)"
            ),
            {"u": committed["user_id"]},
        )
    try:
        invitation = await _queue(committed)
        ownership = await _queue(
            committed, kind="ownership.received", context={"organization_name": "Acme"}
        )
        await test_jobs.run_until_idle(_email_worker(engine))
        assert (await _status(committed, invitation)).status == "cancelled"
        assert (await _status(committed, ownership)).status == "sent"
        assert [m.subject for m in committed["provider"].sent] == [
            "You are now the owner of Acme on Packly"
        ]
    finally:
        async with committed["sessions"]() as s, s.begin():
            await s.execute(
                text("DELETE FROM notification_preferences WHERE user_id = :u"),
                {"u": committed["user_id"]},
            )


async def test_open_breaker_defers_without_calling_the_provider(engine, committed):
    for _ in range(email_service.EMAIL_BREAKER.threshold):
        await email_service.EMAIL_BREAKER.record(transient_failure=True)
    message_id = await _queue(committed)
    w = _email_worker(engine)
    await w.run_once()
    await w.wait_idle()
    assert committed["provider"].sent == []
    assert (await _status(committed, message_id)).status == "queued"
    async with committed["sessions"]() as s:
        row = (
            await s.execute(
                select(Jobs.status, Jobs.last_error_code).where(
                    Jobs.kind == "email.send"
                )
            )
        ).one()
    assert tuple(row) == ("queued", "provider_circuit_open")
    async with committed["sessions"]() as s:
        attempts = await s.scalar(
            select(Jobs.attempts).where(Jobs.kind == "email.send")
        )
    assert attempts == 0  # a deferral does not use one of the message's attempts


async def test_transient_provider_failures_feed_the_breaker(engine, committed):
    from packly.core.redis import redis_client

    committed["provider"].failures = [TransientEmailError("provider_503", 0)]
    await _queue(committed)
    w = _email_worker(engine)
    await w.run_once()
    await w.wait_idle()
    failures = await redis_client.hget("cb:email", "failures")
    assert failures is not None and int(failures) == 1
