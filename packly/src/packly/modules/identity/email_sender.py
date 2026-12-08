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
"""

import asyncio
import hashlib
import logging
import os
import time
from pathlib import Path
from typing import Protocol

import httpx

from packly.core.config import get_settings
from packly.core.metrics import EMAIL_SEND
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
        f"Your Packly sign-in code is {code}.\n\n"
        f"It expires in {minutes} minutes. If you did not request it, "
        "ignore this email."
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
        payload = {
            "from": self._sender,
            "to": [to],
            "subject": "Your Packly sign-in code",
            "text": _otp_text(code, ttl_seconds),
        }
        try:
            async with asyncio.timeout(RESEND_TOTAL_TIMEOUT_SECONDS):
                async with httpx.AsyncClient(
                    timeout=RESEND_TIMEOUT, transport=self._transport
                ) as client:
                    response = await client.post(
                        RESEND_API_URL,
                        json=payload,
                        headers={"Authorization": f"Bearer {self._api_key}"},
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

        if not response.is_success:
            EMAIL_SEND.inc(kind="otp", outcome="failed")
            # The body is not included: it is provider-controlled text.
            raise EmailDeliveryError(
                f"email provider returned HTTP {response.status_code}"
            )
        EMAIL_SEND.inc(kind="otp", outcome="sent")
        logger.info("Sign-in code handed to Resend for %s", mask_email(to))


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
