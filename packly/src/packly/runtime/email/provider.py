"""Email providers behind one protocol (Phase 3, Step 3.4).

A provider only hands a rendered message to an external service. It never
retries (retries are the job's), never logs addresses or content, and
classifies every failure as transient (retry later) or permanent (do not
retry). Error codes are short fixed identifiers, never provider text.
"""

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Protocol

import httpx

from packly.core.metrics import PROVIDER_CALLS, PROVIDER_DURATION
from packly.core.protection import CircuitBreaker
from packly.modules.identity.utils.email import mask_email

logger = logging.getLogger(__name__)

RESEND_API_URL = "https://api.resend.com/emails"
_TIMEOUT = httpx.Timeout(10.0, connect=3.0)
_TOTAL_TIMEOUT_S = 15.0

# One breaker for the provider, shared by every process and by both senders
# (sign-in codes and business email): 5 consecutive transient failures open it
# for 60 s, then one probe is let through.
EMAIL_BREAKER = CircuitBreaker("email", threshold=5, cooldown_s=60.0)

# Email tags (Phase 7.2): ASCII letters, digits, ``_`` and ``-`` only. The
# delivery webhook echoes them, so an event finds its message by id even if it
# arrives before the send handler has recorded the provider's message id.
TAG_MESSAGE = "packly_message"
TAG_KIND = "packly_kind"
_TAG_VALUE = re.compile(r"^[A-Za-z0-9_-]{1,256}$")


def tag_value(text: str) -> str:
    """A tag-safe form of an identifier (``order.updated`` -> ``order_updated``)."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", text)[:256] or "_"


def classify_status(status: int) -> str:
    """``transient`` (retry later) or ``permanent`` (never retry as is).

    429 and 5xx are transient; every other non-2xx (400, 401, 403, 404, 409
    except a concurrent idempotent request, 422) is permanent: retrying the
    identical request cannot succeed. 401/403 mean the configuration is wrong.
    """
    return "transient" if status == 429 or status >= 500 else "permanent"


@dataclass(frozen=True)
class OutgoingEmail:
    to: str
    subject: str
    text: str
    idempotency_key: str
    tags: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        for name, value in self.tags:
            if not (_TAG_VALUE.match(name) and _TAG_VALUE.match(value)):
                raise ValueError("email tags allow only [A-Za-z0-9_-]")


class TransientEmailError(Exception):
    def __init__(self, code: str, retry_after: float | None = None) -> None:
        super().__init__(code)
        self.code, self.retry_after = code, retry_after


class PermanentEmailError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class EmailProvider(Protocol):
    name: str

    async def send(self, message: OutgoingEmail) -> str:
        """Hand the message over; returns the provider's message id."""
        ...


class ConsoleEmailProvider:
    """Development and test: logs that a message was sent (masked address,
    subject only, never the body)."""

    name = "console"

    async def send(self, message: OutgoingEmail) -> str:
        logger.info(
            "DEV ONLY - email %r to %s", message.subject, mask_email(message.to)
        )
        return f"console-{message.idempotency_key}"


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return max(0.0, float(response.headers.get("retry-after", "")))
    except ValueError:
        return None


class ResendEmailProvider:
    name = "resend"

    def __init__(
        self,
        api_key: str,
        sender: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key, self._sender, self._transport = api_key, sender, transport

    def __repr__(self) -> str:  # never show the key
        return "ResendEmailProvider()"

    def payload(self, message: OutgoingEmail) -> dict:
        body: dict = {
            "from": self._sender,
            "to": [message.to],
            "subject": message.subject,
            "text": message.text,
        }
        if message.tags:
            body["tags"] = [{"name": n, "value": v} for n, v in message.tags]
        return body

    async def send(self, message: OutgoingEmail) -> str:
        started = time.perf_counter()
        outcome = "error"
        try:
            message_id = await self._send(message)
            outcome = "ok"
            return message_id
        except TransientEmailError as error:
            outcome = "transient"
            raise error from None
        except PermanentEmailError as error:
            outcome = "permanent"
            raise error from None
        finally:
            PROVIDER_CALLS.inc(provider="resend", outcome=outcome)
            PROVIDER_DURATION.observe(time.perf_counter() - started, provider="resend")

    async def _send(self, message: OutgoingEmail) -> str:
        try:
            async with asyncio.timeout(_TOTAL_TIMEOUT_S):
                async with httpx.AsyncClient(
                    timeout=_TIMEOUT, transport=self._transport
                ) as client:
                    response = await client.post(
                        RESEND_API_URL,
                        json=self.payload(message),
                        headers={
                            "Authorization": f"Bearer {self._api_key}",
                            "Idempotency-Key": message.idempotency_key,
                        },
                    )
        except TimeoutError:
            raise TransientEmailError("provider_timeout") from None
        except httpx.HTTPError as error:
            raise TransientEmailError(f"provider_{type(error).__name__}"[:64]) from None

        status = response.status_code
        if response.is_success:
            try:
                message_id = response.json()["id"]
            except (ValueError, KeyError, TypeError):
                raise PermanentEmailError("provider_bad_response") from None
            if not isinstance(message_id, str) or not 1 <= len(message_id) <= 128:
                raise PermanentEmailError("provider_bad_response")
            return message_id
        if classify_status(status) == "transient":
            raise TransientEmailError(f"provider_{status}", _retry_after(response))
        if status == 409:
            # Only the error NAME is read, compared to fixed values, never logged.
            try:
                name = json.loads(response.content).get("name")
            except (ValueError, AttributeError):
                name = None
            if name == "concurrent_idempotent_requests":
                raise TransientEmailError("provider_idempotency_busy", 5.0)
            raise PermanentEmailError("provider_idempotency_conflict")
        raise PermanentEmailError(f"provider_{status}")


def get_email_provider() -> EmailProvider:
    from packly.core.config import get_settings

    settings = get_settings()
    if settings.email_provider == "resend":
        if settings.resend_api_key is None or not settings.email_from:
            raise RuntimeError("Resend is selected but not configured.")
        return ResendEmailProvider(
            settings.resend_api_key.get_secret_value(), settings.email_from.strip()
        )
    return ConsoleEmailProvider()  # development, test and the e2e outbox
