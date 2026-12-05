"""Helpers shared by the Step 2.1 authentication tests."""

import re

from httpx import AsyncClient, Response

COOKIE = "__Host-packly_rt"
# Exact header shapes (T12). Starlette orders attributes alphabetically.
SET_RE = re.compile(
    rf"^{re.escape(COOKIE)}=([A-Za-z0-9_-]{{64}}); HttpOnly; Max-Age=(\d+); "
    r"Path=/; SameSite=strict; Secure$"
)
CLEAR_RE = re.compile(
    rf'^{re.escape(COOKIE)}=""; expires=[A-Za-z]{{3}}, \d{{2}} [A-Za-z]{{3}} \d{{4}} '
    r"\d{2}:\d{2}:\d{2} GMT; HttpOnly; Max-Age=0; Path=/; SameSite=strict; Secure$"
)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def set_cookie_headers(response: Response) -> list[str]:
    return response.headers.get_list("set-cookie")


def cookie_value(response: Response) -> str | None:
    """The refresh token set by the response, or None (also None when cleared)."""
    for header in set_cookie_headers(response):
        match = re.match(rf"{re.escape(COOKIE)}=([^;]*);", header)
        if match and match.group(1) not in ("", '""'):
            return match.group(1)
    return None


def is_clearing(header: str) -> bool:
    return CLEAR_RE.match(header) is not None


def only_clearing(response: Response) -> bool:
    headers = set_cookie_headers(response)
    return len(headers) == 1 and is_clearing(headers[0])


async def post_with_cookie(
    client: AsyncClient, path: str, token: str | None, **kwargs
) -> Response:
    """POST with exactly this refresh cookie (or none): the jar is not used."""
    client.cookies.clear()
    headers = dict(kwargs.pop("headers", {}) or {})
    if token is not None:
        headers["Cookie"] = f"{COOKIE}={token}"
    response = await client.post(path, headers=headers, **kwargs)
    client.cookies.clear()
    return response


async def refresh(client: AsyncClient, token: str | None) -> Response:
    return await post_with_cookie(client, "/v1/auth/refresh", token)


async def logout(client: AsyncClient, token: str | None) -> Response:
    return await post_with_cookie(client, "/v1/auth/logout", token)
