"""Resend delivery webhook (Phase 3, Step 3.4, design 9.2).

Nothing in the body is trusted before the Svix signature is verified:

* ``svix-id``, ``svix-timestamp`` and ``svix-signature`` are required;
* the timestamp must be within 5 minutes of now (either direction);
* the signature is HMAC-SHA256, keyed with the base64 secret after
  ``whsec_``, over ``<id>.<timestamp>.<raw body>``, compared in constant
  time against every ``v1,`` signature in the header (secret rotation sends
  two);
* only then is the JSON parsed.

The event id is stored in ``webhook_events`` in the SAME transaction as the
status change, so a replay or duplicate delivery is a no-op and a crash never
records an event as handled without its effect.

Phase 7.2:

* the message is found by its ``packly_message`` tag (set at send time), so
  an event that arrives before the send handler recorded the provider id is
  still applied (a ``queued`` message may move straight to ``delivered``);
  untagged events fall back to the provider message id;
* ``email.suppressed`` (the provider refused to send to an address on its
  own suppression list) closes the message as ``suppressed``;
* ``email.delivery_delayed`` changes nothing (the provider keeps retrying)
  but is counted, so a delivery problem is visible;
* ``email_webhook_events_total{event_type,result}`` counts every outcome.

Only ``delivered`` means the receiving server accepted the message; an
accepted API request (``sent``) is never treated as delivery.

In production the secret is required (Settings refuse to start without it,
Phase 7.2): without the webhook, bounces and complaints would never suppress
an address. Elsewhere the endpoint is off (404) until the secret is set. It is outside the CSRF-guarded ``/v1/auth``
prefix (no cookies; signature-authenticated) and rate limited per IP.
"""

import json
import uuid
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.config import get_settings
from packly.core.db import get_db
from packly.core.errors import AppError
from packly.core.metrics import EMAIL_WEBHOOK_EVENTS
from packly.core.protection import async_ip_limit
from packly.runtime.email.models import EmailMessages, EmailSuppressions, WebhookEvents
from packly.runtime.email.provider import TAG_MESSAGE
from packly.runtime.email.service import address_hash
from packly.runtime.email.signing import InvalidSignature, decode_secret, verify

log = structlog.get_logger("email.webhook")
router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])

MAX_BODY = 64 * 1024

# event type -> (new status, statuses it may replace, suppression reason)
# ``queued`` is replaceable because an event can overtake the send handler's
# own "sent" update (the message is then found by its tag).
TRANSITIONS: dict[str, tuple[str, tuple[str, ...], str | None]] = {
    "email.delivered": ("delivered", ("queued", "sent"), None),
    "email.bounced": ("bounced", ("queued", "sent", "delivered"), "bounce"),
    "email.complained": ("complained", ("queued", "sent", "delivered"), "complaint"),
    "email.failed": ("failed", ("queued", "sent"), None),
    "email.suppressed": ("suppressed", ("queued", "sent"), None),
}
# Recorded and counted, but no status change.
OBSERVED_ONLY = frozenset({"email.delivery_delayed", "email.sent"})


def _refuse() -> AppError:
    return AppError(
        "webhook_signature_invalid", "Webhook signature is invalid.", status=401
    )


@router.post(
    "/resend",
    status_code=204,
    include_in_schema=False,
    # Step 3.6: the async limiter only (one limiter counts each request).
    dependencies=[Depends(async_ip_limit(300, 60, scope="webhook"))],
)
async def resend_webhook(
    request: Request, db: Annotated[AsyncSession, Depends(get_db)]
) -> Response:
    secret = get_settings().resend_webhook_secret
    if secret is None:
        raise AppError("not_found", "Not found.", status=404)
    body = await request.body()
    if len(body) > MAX_BODY:
        raise AppError("payload_too_large", "Request body is too large.", status=413)
    try:
        event_id = verify(
            decode_secret(secret.get_secret_value()), dict(request.headers), body
        )
    except InvalidSignature as error:
        log.warning("webhook_refused", reason=str(error))
        EMAIL_WEBHOOK_EVENTS.inc(event_type="unknown", result="refused")
        raise _refuse() from None
    try:
        event = json.loads(body)
        event_type = event["type"]
        data = event.get("data") or {}
        if not isinstance(event_type, str) or not isinstance(data, dict):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        EMAIL_WEBHOOK_EVENTS.inc(event_type="unknown", result="invalid")
        raise AppError(
            "webhook_payload_invalid", "Webhook payload is invalid.", status=400
        ) from None

    new = (
        await db.execute(
            insert(WebhookEvents)
            .values(provider="resend", event_id=event_id)
            .on_conflict_do_nothing()
            .returning(WebhookEvents.event_id)
        )
    ).scalar_one_or_none()
    label = _label(event_type)
    if new is None:
        await db.rollback()
        log.info("webhook_duplicate")
        EMAIL_WEBHOOK_EVENTS.inc(event_type=label, result="duplicate")
        return Response(status_code=204)
    result = await _apply(db, event_type, data)
    await db.commit()
    EMAIL_WEBHOOK_EVENTS.inc(event_type=label, result=result)
    return Response(status_code=204)


def _label(event_type: str) -> str:
    """Bounded metric label: known types only."""
    if event_type in TRANSITIONS or event_type in OBSERVED_ONLY:
        return event_type
    return "other"


def _tagged_message_id(data: dict[str, Any]) -> uuid.UUID | None:
    tags = data.get("tags")
    value = tags.get(TAG_MESSAGE) if isinstance(tags, dict) else None
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


async def _find(db: AsyncSession, data: dict[str, Any]) -> EmailMessages | None:
    message_id = _tagged_message_id(data)
    if message_id is not None:
        found = await db.get(EmailMessages, message_id)
        if found is not None:
            return found
    provider_id = data.get("email_id")
    if isinstance(provider_id, str) and 1 <= len(provider_id) <= 128:
        return await db.scalar(
            select(EmailMessages).where(
                EmailMessages.provider_message_id == provider_id
            )
        )
    return None


async def _apply(db: AsyncSession, event_type: str, data: dict[str, Any]) -> str:
    rule = TRANSITIONS.get(event_type)
    if rule is None:
        if event_type in OBSERVED_ONLY:
            log.info("webhook_observed", event_type=event_type)
            return "observed"
        log.info("webhook_ignored", event_type=event_type[:64])
        return "ignored"
    status, replaces, reason = rule
    message = await _find(db, data)
    if message is not None:
        await db.execute(
            update(EmailMessages)
            .where(EmailMessages.id == message.id, EmailMessages.status.in_(replaces))
            .values(
                status=status,
                **({} if status == "delivered" else {"last_error_code": status}),
            )
        )
    result = "applied" if message is not None else "unmatched"
    if reason is None:
        return result
    bounce = data.get("bounce")
    bounce_type = bounce.get("type") if isinstance(bounce, dict) else None
    if (
        reason == "bounce"
        and isinstance(bounce_type, str)
        and bounce_type.lower()
        in (
            "temporary",
            "transient",
            "undetermined",
        )
    ):
        return result  # a soft bounce never suppresses the address
    hashes: set[str] = set()
    if message is not None and message.to_address_hash:
        hashes.add(message.to_address_hash)
    recipients = data.get("to")
    if isinstance(recipients, list):
        hashes |= {
            address_hash(r)
            for r in recipients[:50]
            if isinstance(r, str) and 3 <= len(r) <= 254
        }
    for value in hashes:
        await db.execute(
            insert(EmailSuppressions)
            .values(address_hash=value, reason=reason)
            .on_conflict_do_nothing()
        )
    log.info("email_suppressed", reason=reason, count=len(hashes))
    return result
