"""Sign-in with Google: OpenID Connect, authorization code flow with PKCE.

The browser only ever sees redirects. The API creates the state, nonce and
PKCE verifier, keeps them in Redis for ten minutes, and binds them to the
browser with a cookie; the callback uses them once. The ID token is received
directly from Google's token endpoint over verified TLS, which OpenID Connect
Core 3.1.3.7 accepts in place of checking its signature; issuer, audience,
expiry and nonce are still checked here.

Google proves ownership of the address only for Gmail and Google Workspace
addresses (``email_verified`` alone may be stale for other domains), so only
those may sign in to, or create, a Packly account by address. Afterwards the
account is recognised by Google's stable subject id.
"""

import base64
import hashlib
import json
import secrets
import time
from dataclasses import asdict, dataclass
from urllib.parse import urlencode

import httpx
import jwt

from packly.core.config import get_settings
from packly.core.redis import redis_client

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
CALLBACK_PATH = "/v1/auth/google/callback"
STATE_TTL = 600
PENDING_TTL = 900
_CLOCK_SKEW = 60
_STATE_KEY = "google:state:{}"
_PENDING_KEY = "google:pending:{}"


class GoogleSignInError(Exception):
    """The sign-in cannot continue. The message is for logs; no secrets."""


class GoogleEmailUnprovenError(GoogleSignInError):
    """Google does not prove who owns this address now."""


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str
    email: str
    name: str


@dataclass(frozen=True)
class _State:
    nonce: str
    verifier: str
    next: str


def enabled() -> bool:
    return get_settings().google_client_id is not None


def safe_next(raw: str | None) -> str:
    """Only a path of this site is accepted as the return target."""
    if (
        not raw
        or len(raw) > 500
        or not raw.startswith("/")
        or raw.startswith(("//", "/\\"))
        or not raw.isprintable()
        or not raw.isascii()
    ):
        return "/"
    return raw


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _redirect_uri() -> str:
    return get_settings().allowed_origins[0] + CALLBACK_PATH


async def begin(next_path: str | None) -> tuple[str, str]:
    """Returns (state for the browser cookie, Google's address)."""
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    stored = _State(nonce=nonce, verifier=verifier, next=safe_next(next_path))
    await redis_client.set(
        _STATE_KEY.format(_digest(state)), json.dumps(asdict(stored)), ex=STATE_TTL
    )
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    query = {
        "client_id": get_settings().google_client_id,
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge.rstrip(b"=").decode(),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return state, f"{AUTHORIZE_URL}?{urlencode(query)}"


async def finish(
    *, code: str | None, state: str | None, cookie: str | None
) -> tuple[GoogleIdentity, str]:
    """Check the callback and exchange the code. Returns (identity, next)."""
    if (
        not state
        or not cookie
        or not secrets.compare_digest(state.encode(), cookie.encode())
    ):
        raise GoogleSignInError("state does not match this browser")
    raw = await redis_client.getdel(_STATE_KEY.format(_digest(state)))
    if raw is None:
        raise GoogleSignInError("state unknown, used or expired")
    if not code:
        raise GoogleSignInError("no code in the callback")
    stored = _State(**json.loads(raw))
    claims = await _exchange(code, stored.verifier)
    return _identity(claims, stored.nonce), stored.next


def _transport() -> httpx.AsyncBaseTransport | None:
    return None  # tests replace this with httpx.MockTransport


async def _exchange(code: str, verifier: str) -> dict:
    settings = get_settings()
    assert settings.google_client_id and settings.google_client_secret
    try:
        async with httpx.AsyncClient(timeout=5.0, transport=_transport()) as client:
            response = await client.post(
                TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "code_verifier": verifier,
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret.get_secret_value(),
                    "redirect_uri": _redirect_uri(),
                },
            )
    except httpx.HTTPError as exc:
        raise GoogleSignInError(f"token request: {type(exc).__name__}") from None
    if not response.is_success:
        raise GoogleSignInError(f"token endpoint answered {response.status_code}")
    try:
        return jwt.decode(
            response.json()["id_token"], options={"verify_signature": False}
        )
    except (ValueError, KeyError, TypeError, jwt.PyJWTError):
        raise GoogleSignInError("unreadable token response") from None


def _identity(claims: dict, nonce: str) -> GoogleIdentity:
    if claims.get("iss") not in ISSUERS:
        raise GoogleSignInError("wrong issuer")
    if claims.get("aud") != get_settings().google_client_id:
        raise GoogleSignInError("wrong audience")
    expires = claims.get("exp")
    if not isinstance(expires, int | float) or expires < time.time() - _CLOCK_SKEW:
        raise GoogleSignInError("expired token")
    presented = claims.get("nonce")
    if not isinstance(presented, str) or not secrets.compare_digest(
        presented.encode(), nonce.encode()
    ):
        raise GoogleSignInError("wrong nonce")
    subject, email = claims.get("sub"), claims.get("email")
    if not isinstance(subject, str) or not 0 < len(subject) <= 255:
        raise GoogleSignInError("no subject")
    if not isinstance(email, str) or not email.isascii() or len(email) > 100:
        raise GoogleEmailUnprovenError("no usable email")
    email = email.strip().lower()
    owned = email.endswith("@gmail.com") or bool(claims.get("hd"))
    if claims.get("email_verified") is not True or not owned:
        raise GoogleEmailUnprovenError("address not proven by Google")
    name = claims.get("name")
    clean = " ".join(name.split())[:150] if isinstance(name, str) else ""
    return GoogleIdentity(subject=subject, email=email, name=clean)


# ───────── A proven Google identity that has no Packly account yet ─────────
async def store_pending(identity: GoogleIdentity) -> str:
    token = secrets.token_urlsafe(32)
    await redis_client.set(
        _PENDING_KEY.format(_digest(token)),
        json.dumps(asdict(identity)),
        ex=PENDING_TTL,
    )
    return token


async def read_pending(token: str | None) -> GoogleIdentity | None:
    if not token or len(token) > 100:
        return None
    raw = await redis_client.get(_PENDING_KEY.format(_digest(token)))
    return None if raw is None else GoogleIdentity(**json.loads(raw))


async def drop_pending(token: str) -> None:
    await redis_client.delete(_PENDING_KEY.format(_digest(token)))
