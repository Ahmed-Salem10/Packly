"""The refresh cookie: one attribute set for setting and clearing (design 6.1).

Production and test: ``__Host-packly_rt; Path=/; Secure; HttpOnly;
SameSite=Strict``, no Domain. Only with AUTH_COOKIE_SECURE=false (accepted in
development only) the name is ``packly_rt`` and ``Secure`` is absent: browsers
refuse a ``__Host-`` cookie without Secure. Starlette's ``delete_cookie``
defaults are never used.
"""

from datetime import UTC, datetime

from fastapi import Request, Response

from packly.core.config import get_settings

SECURE_NAME = "__Host-packly_rt"
INSECURE_NAME = "packly_rt"


def cookie_name() -> str:
    return SECURE_NAME if get_settings().cookie_secure else INSECURE_NAME


def _attributes() -> dict:
    return {
        "path": "/",
        "domain": None,
        "secure": get_settings().cookie_secure,
        "httponly": True,
        "samesite": "strict",
    }


def read_refresh_cookie(request: Request) -> str | None:
    return request.cookies.get(cookie_name())


def set_refresh_cookie(response: Response, token: str, expires_at: datetime) -> None:
    max_age = max(int((expires_at - datetime.now(UTC)).total_seconds()), 0)
    response.set_cookie(cookie_name(), token, max_age=max_age, **_attributes())


def clear_refresh_cookie(response: Response) -> None:
    response.set_cookie(cookie_name(), "", max_age=0, expires=0, **_attributes())
