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

The endpoint is off (404) until ``RESEND_WEBHOOK_SECRET`` is set (Q8: built
now, enabled with hosting). It is outside the CSRF-guarded ``/v1/auth``
prefix (no cookies; signature-authenticated) and rate limited per IP.
"""

import json
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.config import get_settings
from packly.core.db import get_db
from packly.core.errors import AppError
from packly.core.protection import async_ip_limit
from packly.runtime.email.models import EmailMessages, EmailSuppressions, WebhookEvents
from packly.runtime.email.service import address_hash
from packly.runtime.email.signing import InvalidSignature, decode_secret, verify

log = structlog.get_logger("email.webhook")
router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])

MAX_BODY = 64 * 1024

# event type -> (new status, statuses it may replace, suppression reason)
TRANSITIONS: dict[str, tuple[str, tuple[str, ...], str | None]] = {
    "email.delivered": ("delivered", ("sent",), None),
    "email.bounced": ("bounced", ("sent", "delivered"), "bounce"),
    "email.complained": ("complained", ("sent", "delivered"), "complaint"),
    "email.failed": ("failed", ("queued", "sent"), None),
}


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
        raise _refuse() from None
    try:
        event = json.loads(body)
        event_type = event["type"]
        data = event.get("data") or {}
        if not isinstance(event_type, str) or not isinstance(data, dict):
            raise TypeError
    except (ValueError, KeyError, TypeError):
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
    if new is None:
        await db.rollback()
        log.info("webhook_duplicate")
        return Response(status_code=204)
    await _apply(db, event_type, data)
    await db.commit()
    return Response(status_code=204)


async def _apply(db: AsyncSession, event_type: str, data: dict[str, Any]) -> None:
    rule = TRANSITIONS.get(event_type)
    if rule is None:
        log.info("webhook_ignored", event_type=event_type[:64])
        return
    status, replaces, reason = rule
    provider_id = data.get("email_id")
    message = None
    if isinstance(provider_id, str) and 1 <= len(provider_id) <= 128:
        message = await db.scalar(
            select(EmailMessages).where(
                EmailMessages.provider_message_id == provider_id
            )
        )
    if message is not None:
        await db.execute(
            update(EmailMessages)
            .where(EmailMessages.id == message.id, EmailMessages.status.in_(replaces))
            .values(
                status=status,
                **({} if status == "delivered" else {"last_error_code": status}),
            )
        )
    if reason is None:
        return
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
        return  # a soft bounce never suppresses the address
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
