"""Delivery of sign-in codes by email.

One small interface (``EmailSender``) so the routes do not depend on a
provider, and tests can inject a fake without network access:

* ``ConsoleEmailSender``: writes the code to the application log. Development
  and test only (the settings reject it in production).
* ``ResendEmailSender``: one HTTPS request to the Resend API per code.

No retries happen inside a request: on failure the caller discards the code
and the client may ask for a new one (rate limits still apply). Errors never
contain the API key, the code or the provider's response body.
"""

import asyncio
import logging
from typing import Protocol

import httpx

from packly.core.config import get_settings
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
            raise EmailDeliveryError(
                "email provider request failed (total timeout)"
            ) from None
        except httpx.HTTPError as exc:
            # Type only: httpx messages can include the URL or request details.
            raise EmailDeliveryError(
                f"email provider request failed ({type(exc).__name__})"
            ) from None

        if not response.is_success:
            # The body is not included: it is provider-controlled text.
            raise EmailDeliveryError(
                f"email provider returned HTTP {response.status_code}"
            )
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
    return ConsoleEmailSender()
