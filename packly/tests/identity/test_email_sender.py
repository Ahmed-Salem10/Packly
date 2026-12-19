"""Email providers. No network: Resend is exercised with httpx.MockTransport."""

import asyncio
import json
import logging
import time

import httpx
import pytest

from packly.modules.identity import email_sender as email_module
from packly.modules.identity.email_sender import (
    RESEND_API_URL,
    ConsoleEmailSender,
    EmailDeliveryError,
    OutboxEmailSender,
    ResendEmailSender,
    get_email_sender,
    outbox_file_name,
)

# Phase 7.2: injected provider failures must not open the shared breaker
# for the next test.
pytestmark = pytest.mark.usefixtures("reset_email_breaker")

API_KEY = "re_FAKEkey_sentinel_0123456789"  # fake, never sent anywhere
SENDER = "Packly <no-reply@example.invalid>"


def resend(handler) -> ResendEmailSender:
    return ResendEmailSender(API_KEY, SENDER, transport=httpx.MockTransport(handler))


async def test_resend_sends_one_authorized_request():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "fake-id"})

    await resend(handler).send_otp("ali@example.com", "123456", 300)

    assert len(seen) == 1
    request = seen[0]
    assert str(request.url) == RESEND_API_URL
    assert request.method == "POST"
    assert request.headers["Authorization"] == f"Bearer {API_KEY}"
    body = json.loads(request.content)
    assert body["from"] == SENDER
    assert body["to"] == ["ali@example.com"]
    assert "123456" in body["text"]
    assert "5 minutes" in body["text"]


@pytest.mark.parametrize("status", [400, 401, 403, 422, 429, 500, 503])
async def test_resend_non_2xx_raises_a_safe_error(status):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"message": f"provider says {API_KEY}"})

    with pytest.raises(EmailDeliveryError) as excinfo:
        await resend(handler).send_otp("ali@example.com", "123456", 300)

    message = str(excinfo.value)
    assert f"HTTP {status}" in message
    assert API_KEY not in message and "123456" not in message
    assert "provider says" not in message  # the body is never echoed


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectTimeout("timed out"),
        httpx.ReadTimeout("timed out"),
        httpx.ConnectError("refused"),
    ],
)
async def test_resend_network_failures_raise_a_safe_error(error):
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(EmailDeliveryError) as excinfo:
        await resend(handler).send_otp("ali@example.com", "123456", 300)

    message = str(excinfo.value)
    assert type(error).__name__ in message
    assert API_KEY not in message and "123456" not in message
    assert excinfo.value.__cause__ is None  # nothing chained that could carry details


async def test_resend_success_log_has_no_secret_or_code(caplog):
    caplog.set_level(logging.DEBUG)

    await resend(lambda request: httpx.Response(200, json={})).send_otp(
        "ali@example.com", "123456", 300
    )

    assert API_KEY not in caplog.text
    assert "123456" not in caplog.text
    assert "ali@example.com" not in caplog.text


def test_resend_repr_hides_the_key():
    assert API_KEY not in repr(ResendEmailSender(API_KEY, SENDER))


def test_resend_uses_explicit_timeouts():
    assert email_module.RESEND_TIMEOUT.read is not None
    assert email_module.RESEND_TIMEOUT.connect is not None
    assert email_module.RESEND_TOTAL_TIMEOUT_SECONDS == 5.0


async def test_resend_total_timeout_bounds_a_slow_provider(monkeypatch):
    """L1: a provider that keeps the connection busy is cut off as a whole."""
    monkeypatch.setattr(email_module, "RESEND_TOTAL_TIMEOUT_SECONDS", 0.05)

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(2)
        return httpx.Response(200)

    started = time.monotonic()
    with pytest.raises(EmailDeliveryError, match="total timeout") as excinfo:
        await resend(slow).send_otp("ali@example.com", "123456", 300)

    assert time.monotonic() - started < 1.0
    assert API_KEY not in str(excinfo.value)
    assert excinfo.value.__cause__ is None


async def test_console_sender_logs_the_code_for_development(caplog):
    caplog.set_level(logging.INFO)
    await ConsoleEmailSender().send_otp("ali@example.com", "654321", 300)
    assert "654321" in caplog.text
    assert "ali@example.com" not in caplog.text  # address masked


def test_tests_use_the_console_provider_by_default():
    # The test settings never select Resend: no real email is sent by the suite.
    assert isinstance(get_email_sender(), ConsoleEmailSender)


# ───────────── Outbox sender (O8, end-to-end tests only) ─────────────
async def test_outbox_sender_writes_the_code_under_a_hashed_name(tmp_path):
    await OutboxEmailSender(str(tmp_path)).send_otp("Ali@Example.com ", "123456", 300)
    files = list(tmp_path.iterdir())
    assert [f.name for f in files] == [outbox_file_name("ali@example.com")]
    assert files[0].read_text(encoding="ascii") == "123456"
    assert "ali" not in files[0].name.lower()


async def test_outbox_sender_replaces_the_previous_code(tmp_path):
    sender = OutboxEmailSender(str(tmp_path))
    await sender.send_otp("a@example.com", "111111", 300)
    await sender.send_otp("a@example.com", "222222", 300)
    assert (tmp_path / outbox_file_name("a@example.com")).read_text() == "222222"
    assert len(list(tmp_path.iterdir())) == 1


def test_outbox_sender_is_selected_only_under_test(monkeypatch, tmp_path):
    from packly.core import config

    settings = config.get_settings()
    monkeypatch.setattr(settings, "email_provider", "outbox")
    monkeypatch.setattr(settings, "email_outbox_dir", str(tmp_path))
    assert isinstance(get_email_sender(), OutboxEmailSender)
    monkeypatch.setattr(settings, "app_env", "development")
    with pytest.raises(RuntimeError, match="end-to-end tests only"):
        get_email_sender()


async def test_outbox_retries_while_a_reader_holds_the_file(tmp_path, monkeypatch):
    """Windows refuses os.replace while another process has the target open
    (the browser-test helper reading the code); the write retries."""
    import os

    from packly.modules.identity import email_sender as module

    real_replace = os.replace
    calls = {"n": 0}

    def busy_twice(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(13, "Access is denied")
        return real_replace(src, dst)

    monkeypatch.setattr(module.os, "replace", busy_twice)
    sender = module.OutboxEmailSender(str(tmp_path))
    await sender.send_otp("Reader@Example.com", "123456", 300)
    target = tmp_path / module.outbox_file_name("reader@example.com")
    assert target.read_text(encoding="ascii") == "123456"
    assert calls["n"] == 3
