"""Access tokens (JWT) and refresh-token helpers.

Access token claims (Step 2.1 design 5.1): ``iss``, ``aud``, ``sub`` (user id),
``sid`` (session id), ``type``, ``iat``, ``exp``, ``jti``. No organization or
role: authorization is always read from the database (layers 2 and 3).
"""

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from packly.core.config import get_settings

TOKEN_ISSUER = "packly"
TOKEN_AUDIENCE = "packly-api"
_REQUIRED_CLAIMS = ["exp", "iat", "sub", "sid", "type", "iss", "aud"]


class TokenError(Exception):
    """An access token is missing, malformed, expired or of the wrong kind.

    The message is for logs and tests only; the API always answers with one
    generic 401 (D16).
    """


@dataclass(frozen=True)
class AccessClaims:
    user_id: uuid.UUID
    session_id: uuid.UUID


# ───────────────────────── Access token (JWT) ─────────────────────────
def create_access_token(
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    ttl: int | None = None,
) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    if ttl is None:
        ttl = settings.access_token_expire_seconds

    claims = {
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
        "sub": str(user_id),
        "sid": str(session_id),
        "type": "access",
        "iat": now,
        "exp": now + timedelta(seconds=ttl),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(
        claims,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )


def decode_token(token: str) -> AccessClaims:
    settings = get_settings()
    try:
        data = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],  # pin the algorithm
            audience=TOKEN_AUDIENCE,
            issuer=TOKEN_ISSUER,
            options={"require": _REQUIRED_CLAIMS},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("Token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("Invalid token") from exc

    if data.get("type") != "access":
        raise TokenError("Wrong token type")

    try:
        return AccessClaims(
            user_id=uuid.UUID(str(data["sub"])),
            session_id=uuid.UUID(str(data["sid"])),
        )
    except (ValueError, TypeError) as exc:
        raise TokenError("Invalid token claims") from exc


# ───────────────────────── Refresh token (opaque) ─────────────────────────
REFRESH_TOKEN_BYTES = 48  # 384 random bits; token_urlsafe gives 64 characters
REFRESH_TOKEN_MAX_LENGTH = 128  # longer cookie values are rejected unread


def create_refresh_token() -> str:
    """Random 384-bit string. It is NOT a JWT: the server only stores its hash."""
    return secrets.token_urlsafe(REFRESH_TOKEN_BYTES)


def hash_refresh_token(token: str) -> str:
    # The token already has high entropy, so a fast hash is enough (no bcrypt needed).
    return hashlib.sha256(token.encode()).hexdigest()


def verify_refresh_token(token: str, token_hash: str) -> bool:
    return hmac.compare_digest(hash_refresh_token(token), token_hash)
