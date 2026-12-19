"""Queueing and sending business email (Phase 3, Step 3.4, design 9.2).

``queue_email`` adds a message row and its ``email.send`` job to the
caller's transaction (both exist only if the business change commits).

The handler is idempotent and safe under at-least-once delivery:

1. a short transaction reads the message (only ``queued`` is sent), the
   recipient's current address, suppression and preference;
2. the provider call runs OUTSIDE any transaction, with
   ``Idempotency-Key: email:<message id>`` (the provider replays the first
   successful response for 24 hours; the job's retry window is far shorter);
3. a guarded update records ``sent`` (``WHERE status = 'queued'``).

A re-run after step 2 succeeded but step 3 did not gets the provider's
replayed response, so the recipient receives one email.

Phase 7.2 additions:

* **Staleness guard.** A message older than ``EMAIL_MAX_SEND_AGE`` (by the
  database clock) is never sent; it is closed as ``cancelled`` with
  ``last_error_code = 'expired'``. The provider's idempotency window is 24
  hours, so a send after it could duplicate one that already went out; and a
  late notice (a deadline that passed, an invitation already answered)
  misleads. This also makes a restored backup safe: an old queued message is
  never sent late (see ``docs/operations/backup-restore.md``).
* **Tags.** Every send carries ``packly_message=<message id>``, so the
  delivery webhook finds its message by id even if the event arrives before
  step 3 recorded the provider id.
* Step 3 records the provider id even if the webhook already moved the status
  on (``delivered`` before ``sent``); only the status change is guarded.
"""

import hashlib
import uuid
from typing import Any

import structlog
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.metrics import EMAIL_SEND
from packly.core.protection import CircuitOpen
from packly.modules.identity.models import Users
from packly.runtime.email.models import EmailMessages, EmailSuppressions
from packly.runtime.email.provider import (
    EMAIL_BREAKER,
    TAG_KIND,
    TAG_MESSAGE,
    OutgoingEmail,
    PermanentEmailError,
    TransientEmailError,
    get_email_provider,
    tag_value,
)
from packly.runtime.email.templates import TEMPLATES
from packly.runtime.jobs.enqueue import enqueue
from packly.runtime.jobs.registry import (
    JobContext,
    JobDeferred,
    JobPayload,
    PermanentJobError,
    TransientJobError,
    job_kind,
)

log = structlog.get_logger("email")

# Total retry window: sum of min(30 * 2**k, 1800) for 7 retries is well under
# 4 hours, inside the provider's 24 hour idempotency window.
SEND_MAX_ATTEMPTS = 8
# Never send a message queued longer ago than this (database clock). Below
# the provider's 24 h idempotency window; far above the retry window (~1 h of
# backoff, plus circuit-breaker deferrals that do not use attempts).
EMAIL_MAX_SEND_AGE_HOURS = 12
__all__ = ["EMAIL_BREAKER", "queue_email", "send_email"]


def address_hash(address: str) -> str:
    """Pseudonymous key for suppression matching (not anonymous: an address
    can be confirmed by hashing a guess; never exposed by any API)."""
    return hashlib.sha256(
        ("packly-email:" + address.strip().lower()).encode()
    ).hexdigest()


async def preference_allows(
    session: AsyncSession, user_id: uuid.UUID, category: str
) -> bool:
    """Per-user email opt-out (Step 3.5 replaces the default)."""
    from packly.runtime.email import preferences

    return await preferences.email_enabled(session, user_id, category)


async def queue_email(
    session: AsyncSession,
    kind: str,
    *,
    to_user_id: uuid.UUID,
    organization_id: uuid.UUID | None = None,
    context: dict[str, Any] | None = None,
) -> uuid.UUID:
    """Create the message and its send job in the caller's transaction."""
    template = TEMPLATES[kind]  # KeyError for an unknown template: a bug
    context = dict(context or {})
    if set(context) != template.context_keys:
        raise ValueError(f"{kind} needs exactly {sorted(template.context_keys)}")
    message = EmailMessages(
        kind=kind,
        to_user_id=to_user_id,
        organization_id=organization_id,
        context=context,
    )
    session.add(message)
    await session.flush()
    await enqueue(
        session,
        "email.send",
        {"message_id": str(message.id)},
        organization_id=organization_id,
        dedupe_key=f"email:{message.id}",
    )
    return message.id


class SendEmail(JobPayload):
    message_id: uuid.UUID


async def _close(
    ctx: JobContext, message_id: uuid.UUID, status: str, code: str | None
) -> None:
    async with ctx.sessions() as session, session.begin():
        await session.execute(
            update(EmailMessages)
            .where(EmailMessages.id == message_id, EmailMessages.status == "queued")
            .values(status=status, last_error_code=code)
        )


@job_kind(
    "email.send",
    SendEmail,
    queue="email",
    max_attempts=SEND_MAX_ATTEMPTS,
    timeout_s=30,
    lease_s=120,
    backoff_base_s=30,
    backoff_cap_s=1800,
)
async def send_email(ctx: JobContext, payload: SendEmail) -> dict[str, Any]:
    async with ctx.sessions() as session:
        message = await session.get(EmailMessages, payload.message_id)
        if message is None or message.status != "queued":
            # Already sent, closed, or deleted with its organization.
            return {"status": message.status if message else "missing"}
        stale = await session.scalar(
            select(
                EmailMessages.created_at
                < func.now() - text(f"interval '{EMAIL_MAX_SEND_AGE_HOURS} hours'")
            ).where(EmailMessages.id == message.id)
        )
        if stale:
            await _close(ctx, message.id, "cancelled", "expired")
            EMAIL_SEND.inc(kind=message.kind, outcome="expired")
            log.info("email_expired", email_kind=message.kind)
            return {"status": "cancelled", "reason": "expired"}
        template = TEMPLATES.get(message.kind)
        if template is None:
            await _close(ctx, message.id, "failed", "unknown_template")
            raise PermanentJobError("unknown_template")
        user = (
            await session.get(Users, message.to_user_id) if message.to_user_id else None
        )
        if user is None:
            await _close(ctx, message.id, "cancelled", "recipient_gone")
            EMAIL_SEND.inc(kind=message.kind, outcome="cancelled")
            return {"status": "cancelled"}
        hashed = address_hash(user.email)
        suppressed = await session.scalar(
            select(EmailSuppressions.address_hash).where(
                EmailSuppressions.address_hash == hashed
            )
        )
        allowed = template.transactional or await preference_allows(
            session, user.id, template.category
        )
        subject, body = template.render(message.context, user.name)
        address, kind = user.email, message.kind

    if suppressed or not allowed:
        status = "suppressed" if suppressed else "cancelled"
        await _close(
            ctx, payload.message_id, status, "suppressed" if suppressed else "opted_out"
        )
        EMAIL_SEND.inc(kind=kind, outcome=status)
        return {"status": status}

    async with ctx.sessions() as session, session.begin():  # record the address used
        await session.execute(
            update(EmailMessages)
            .where(EmailMessages.id == payload.message_id)
            .values(to_address_hash=hashed)
        )

    try:
        await EMAIL_BREAKER.before_call()
    except CircuitOpen as open_:
        # The provider was not called: deferred until the breaker's next
        # probe, without using one of the message's attempts.
        EMAIL_SEND.inc(kind=kind, outcome="deferred")
        raise JobDeferred("provider_circuit_open", open_.retry_after) from None
    try:
        provider_id = await get_email_provider().send(
            OutgoingEmail(
                address,
                subject,
                body,
                f"email:{payload.message_id}",
                tags=(
                    (TAG_MESSAGE, str(payload.message_id)),
                    (TAG_KIND, tag_value(kind)),
                ),
            )
        )
    except TransientEmailError as error:
        await EMAIL_BREAKER.record(transient_failure=True)
        if ctx.attempt >= ctx.max_attempts:
            await _close(ctx, payload.message_id, "failed", error.code)
            EMAIL_SEND.inc(kind=kind, outcome="failed")
        else:
            EMAIL_SEND.inc(kind=kind, outcome="retried")
        raise TransientJobError(error.code, error.retry_after) from None
    except PermanentEmailError as error:
        await EMAIL_BREAKER.record(transient_failure=False)  # the provider answered
        await _close(ctx, payload.message_id, "failed", error.code)
        EMAIL_SEND.inc(kind=kind, outcome="failed")
        raise PermanentJobError(error.code) from None

    await EMAIL_BREAKER.record(transient_failure=False)
    async with ctx.sessions() as session, session.begin():
        await session.execute(
            update(EmailMessages)
            .where(
                EmailMessages.id == payload.message_id, EmailMessages.status == "queued"
            )
            .values(status="sent", provider_message_id=provider_id, sent_at=_now())
        )
        # A delivery event may have arrived first (matched by tag) and moved
        # the status on; still record which provider message this was.
        await session.execute(
            update(EmailMessages)
            .where(
                EmailMessages.id == payload.message_id,
                EmailMessages.provider_message_id.is_(None),
            )
            .values(provider_message_id=provider_id, sent_at=_now())
        )
    EMAIL_SEND.inc(kind=kind, outcome="sent")
    log.info("email_sent", email_kind=kind)
    return {"status": "sent"}


def _now():
    from sqlalchemy import func

    return func.now()
