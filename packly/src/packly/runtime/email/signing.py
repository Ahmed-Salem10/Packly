"""Svix webhook signatures (Resend). No application imports: the settings
validator uses :func:`decode_secret`."""

import base64
import binascii
import hashlib
import hmac
import time

TOLERANCE_S = 300


class InvalidSignature(Exception):
    pass


def decode_secret(secret: str) -> bytes:
    value = secret.strip()
    value = value.removeprefix("whsec_")
    try:
        key = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(
            "RESEND_WEBHOOK_SECRET is not a valid signing secret"
        ) from None
    if len(key) < 16:
        raise ValueError("RESEND_WEBHOOK_SECRET is not a valid signing secret")
    return key


def sign(key: bytes, event_id: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(
        key, f"{event_id}.{timestamp}.".encode() + body, hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode()


def verify(
    key: bytes, headers: dict[str, str], body: bytes, now: float | None = None
) -> str:
    """Return the event id if the request is authentic; else InvalidSignature."""
    event_id = headers.get("svix-id", "")
    timestamp = headers.get("svix-timestamp", "")
    signatures = headers.get("svix-signature", "")
    if not (
        1 <= len(event_id) <= 128 and event_id.isascii() and event_id.isprintable()
    ):
        raise InvalidSignature("id")
    if not timestamp.isdigit() or len(timestamp) > 12:
        raise InvalidSignature("timestamp")
    if abs((now if now is not None else time.time()) - int(timestamp)) > TOLERANCE_S:
        raise InvalidSignature("timestamp")
    expected = sign(key, event_id, timestamp, body).encode()
    for part in signatures.split(" ")[:8]:
        version, _, value = part.partition(",")
        if version == "v1" and hmac.compare_digest(value.encode(), expected):
            return event_id
    raise InvalidSignature("signature")
