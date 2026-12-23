"""Delivery of sign-in codes by email.

One small interface (``EmailSender``) so the routes do not depend on a
provider, and tests can inject a fake without network access:

* ``ConsoleEmailSender``: writes the code to the application log. Development
  and test only (the settings reject it in production).
* ``ResendEmailSender``: one HTTPS request to the Resend API per code.
* ``OutboxEmailSender``: browser end-to-end tests only (O8). Writes the code to
  a file named after a hash of the address; the settings accept it only under
  ``APP_ENV=test``.

No retries happen inside a request: on failure the caller discards the code
and the client may ask for a new one (rate limits still apply). Errors never
contain the API key, the code or the provider's response body.

Phase 7.2:

* the provider's shared circuit breaker (also used by business email) is
  checked first: while it is open the request fails at once with 503 instead
  of waiting for a provider that is known to be down; every outcome is
  recorded in the breaker;
* each failure is classified ``transient`` (timeout, connection error, 429,
  5xx) or ``permanent`` (any other 4xx: wrong key, unverified sender, invalid
  recipient) in the log and the ``email_otp_failures_total`` metric, so an
  operator can tell an outage from a configuration error;
* every request carries a fresh ``Idempotency-Key`` (``otp:<uuid4>``): a new
  code is a new message, never a replay of an older one;
* the message is tagged ``packly_kind=otp`` so delivery events (bounces,
  complaints) are attributable without storing the address.

A code is stored only after the provider accepted the message (see the
route), and an accepted request is NOT proof of delivery: bounces and
complaints arrive later through the signed webhook.
"""

import asyncio
import hashlib
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Protocol

import httpx

from packly.core.config import get_settings
from packly.core.metrics import EMAIL_OTP_FAILURES, EMAIL_SEND
from packly.core.protection import CircuitOpen
from packly.modules.identity.utils.email import mask_email

logger = logging.getLogger(__name__)

RESEND_API_URL = "https://api.resend.com/emails"
# httpx timeouts apply per phase (connect, write, each read), not in total.
RESEND_TIMEOUT = httpx.Timeout(5.0, connect=3.0)
# Upper bound for the whole provider call; the request fails with 503 after it.
RESEND_TOTAL_TIMEOUT_SECONDS = 5.0


class EmailDeliveryError(Exception):
    """The code could not be handed to the email provider. Safe to log."""


class EmailSender(Protocol):
    async def send_otp(self, to: str, code: str, ttl_seconds: int) -> None: ...


def _otp_text(code: str, ttl_seconds: int) -> str:
    minutes = max(1, ttl_seconds // 60)
    return (
        f"كود التأكيد الخاص بك على Packly هو: {code}\n\n"
        f"الكود صالح لمدة {minutes} دقائق. متشاركوش مع أي حد، وفريق Packly "
        "عمره ما هيطلبه منك. لو مش إنت اللي طلبته، تجاهل الرسالة."
    )


class ConsoleEmailSender:
    """Development/test only: logs the code instead of sending it."""

    async def send_otp(self, to: str, code: str, ttl_seconds: int) -> None:
        logger.info("DEV ONLY - email OTP for %s: %s", mask_email(to), code)


def outbox_file_name(email: str) -> str:
    """File name for an address: no address appears on disk (O8)."""
    return hashlib.sha256(email.strip().lower().encode()).hexdigest() + ".code"


class OutboxEmailSender:
    """End-to-end tests only (APP_ENV=test, enforced by the settings)."""

    def __init__(self, directory: str) -> None:
        self._directory = Path(directory)

    async def send_otp(self, to: str, code: str, ttl_seconds: int) -> None:
        await asyncio.to_thread(self._write, outbox_file_name(to), code)

    def _write(self, name: str, code: str) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        target = self._directory / name
        temp = target.with_suffix(".tmp")
        temp.write_text(code, encoding="ascii")
        # Readers never see a partial file. On Windows the replace fails while
        # a reader (the browser-test helper) has the target open: retry
        # briefly instead of failing the sign-in request.
        for attempt in range(20):
            try:
                os.replace(temp, target)
                return
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)


class ResendEmailSender:
    def __init__(
        self,
        api_key: str,
        sender: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._sender = sender
        self._transport = transport  # tests inject httpx.MockTransport

    def __repr__(self) -> str:  # never show the key
        return "ResendEmailSender()"

    async def send_otp(self, to: str, code: str, ttl_seconds: int) -> None:
        # Imported here: the runtime email package imports identity models.
        from packly.runtime.email.provider import (
            EMAIL_BREAKER,
            TAG_KIND,
            classify_status,
        )

        payload = {
            "from": self._sender,
            "to": [to],
            "subject": "كود التأكيد على Packly",
            "text": _otp_text(code, ttl_seconds),
            "tags": [{"name": TAG_KIND, "value": "otp"}],
        }
        try:
            await EMAIL_BREAKER.before_call()
        except CircuitOpen:
            EMAIL_SEND.inc(kind="otp", outcome="deferred")
            EMAIL_OTP_FAILURES.inc(classification="circuit_open")
            raise EmailDeliveryError("email provider circuit open") from None
        try:
            response = await self._post(payload)
        except EmailDeliveryError:
            await EMAIL_BREAKER.record(transient_failure=True)
            EMAIL_OTP_FAILURES.inc(classification="transient")
            raise
        if not response.is_success:
            classification = classify_status(response.status_code)
            await EMAIL_BREAKER.record(transient_failure=classification == "transient")
            EMAIL_SEND.inc(kind="otp", outcome="failed")
            EMAIL_OTP_FAILURES.inc(classification=classification)
            # The body is not included: it is provider-controlled text.
            raise EmailDeliveryError(
                f"email provider returned HTTP {response.status_code} ({classification})"
            )
        await EMAIL_BREAKER.record(transient_failure=False)
        EMAIL_SEND.inc(kind="otp", outcome="sent")
        logger.info("Sign-in code handed to Resend for %s", mask_email(to))

    async def _post(self, payload: dict) -> httpx.Response:
        try:
            async with asyncio.timeout(RESEND_TOTAL_TIMEOUT_SECONDS):
                async with httpx.AsyncClient(
                    timeout=RESEND_TIMEOUT, transport=self._transport
                ) as client:
                    return await client.post(
                        RESEND_API_URL,
                        json=payload,
                        headers={
                            "Authorization": f"Bearer {self._api_key}",
                            "Idempotency-Key": f"otp:{uuid.uuid4()}",
                        },
                    )
        except TimeoutError:
            EMAIL_SEND.inc(kind="otp", outcome="failed")
            raise EmailDeliveryError(
                "email provider request failed (total timeout)"
            ) from None
        except httpx.HTTPError as exc:
            EMAIL_SEND.inc(kind="otp", outcome="failed")
            # Type only: httpx messages can include the URL or request details.
            raise EmailDeliveryError(
                f"email provider request failed ({type(exc).__name__})"
            ) from None


def get_email_sender() -> EmailSender:
    """FastAPI dependency; tests override it with a fake."""
    settings = get_settings()
    if settings.email_provider == "resend":
        # Settings validation guarantees both values for this provider.
        if settings.resend_api_key is None or not settings.email_from:
            raise RuntimeError("Resend is selected but not configured.")
        return ResendEmailSender(
            settings.resend_api_key.get_secret_value(), settings.email_from.strip()
        )
    if settings.email_provider == "outbox":
        # Settings validation allows this only under APP_ENV=test.
        if settings.app_env != "test" or not settings.email_outbox_dir:
            raise RuntimeError("The outbox email sender is for end-to-end tests only.")
        return OutboxEmailSender(settings.email_outbox_dir)
    return ConsoleEmailSender()
