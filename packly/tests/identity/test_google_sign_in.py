"""Sign-in with Google against a fake token endpoint (no network)."""

import time
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from sqlalchemy import select, update

from packly.core.config import ConfigError, Settings, get_settings
from packly.core.security import decode_token
from packly.modules.identity import google
from packly.modules.identity.models import Memberships, Users

CLIENT = "123-abc.apps.googleusercontent.com"
START = "/v1/auth/google/start"
CALLBACK = google.CALLBACK_PATH
STATE_COOKIE = "__Host-packly_google_state"
PENDING_COOKIE = "__Host-packly_google_pending"


class FakeGoogle:
    def __init__(self):
        self.claims: dict = {}
        self.requests: list[dict] = []
        self.status = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == google.TOKEN_URL
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.requests.append(form)
        token = jwt.encode(self.claims, "k" * 32, algorithm="HS256")
        return httpx.Response(self.status, json={"id_token": token})


@pytest.fixture
def fake(monkeypatch):
    base = get_settings()
    configured = base.model_copy(
        update={
            "google_client_id": CLIENT,
            "google_client_secret": type(base.jwt_secret_key)("google-value"),
        }
    )
    monkeypatch.setattr(google, "get_settings", lambda: configured)
    server = FakeGoogle()
    monkeypatch.setattr(
        google, "_transport", lambda: httpx.MockTransport(server.handler)
    )
    return server


def _email() -> str:
    return f"g{uuid.uuid4().hex[:12]}@gmail.com"


async def _begin(client, fake, address, *, next_path=None, **claims):
    client.cookies.clear()
    r = await client.get(START, params={"next": next_path} if next_path else {})
    assert r.status_code == 303, r.text
    query = {
        k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()
    }
    cookie = r.cookies[STATE_COOKIE]
    client.cookies.clear()
    fake.claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT,
        "exp": int(time.time()) + 600,
        "nonce": query["nonce"],
        "sub": uuid.uuid4().hex,
        "email": address,
        "email_verified": True,
        "name": "Mona  Adel",
        **claims,
    }
    return query, cookie


async def _finish(client, state, cookie, **params):
    r = await client.get(
        CALLBACK,
        params={"state": state, "code": "abc", **params},
        headers={"Cookie": f"{STATE_COOKIE}={cookie}"},
    )
    client.cookies.clear()
    return r


def _cookie(response, name):
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(f"{name}="):
            return header.split(";")[0].split("=", 1)[1]
    return None


async def test_off_without_configuration(client):
    assert (await client.get("/v1/auth/options")).json() == {"google": False}
    for path in (START, CALLBACK, "/v1/auth/google/pending"):
        assert (await client.get(path)).status_code == 404


async def test_known_gmail_address_signs_in_to_the_same_account(
    client, fake, make_user, db_session
):
    email = _email()
    user = await make_user()
    user_id = user.id
    await db_session.execute(
        update(Users).where(Users.id == user_id).values(email=email)
    )
    await db_session.commit()
    assert (await client.get("/v1/auth/options")).json() == {"google": True}
    query, cookie = await _begin(client, fake, email, next_path="/invitations?x=1")
    assert query["code_challenge_method"] == "S256"
    assert query["redirect_uri"].endswith(CALLBACK)
    r = await _finish(client, query["state"], cookie)
    assert (r.status_code, r.headers["location"]) == (303, "/invitations?x=1")
    assert _cookie(r, "__Host-packly_rt")
    assert fake.requests[0]["code_verifier"]
    subject = fake.claims["sub"]
    linked = await db_session.scalar(
        select(Users.google_subject).where(Users.id == user_id)
    )
    assert linked == subject

    # Later the subject decides, even if Google reports another address.
    query, cookie = await _begin(client, fake, _email(), sub=subject)
    r = await _finish(client, query["state"], cookie)
    assert r.headers["location"] == "/"

    # Another Google id with the same address is refused.
    query, cookie = await _begin(client, fake, email)
    r = await _finish(client, query["state"], cookie)
    assert r.headers["location"] == "/login?google=account"
    assert _cookie(r, "__Host-packly_rt") is None


async def test_new_person_completes_the_form_without_a_code(client, fake, db_session):
    email = _email()
    query, cookie = await _begin(client, fake, email, next_path="/invitations")
    r = await _finish(client, query["state"], cookie)
    assert r.headers["location"] == "/register?google=1&next=%2Finvitations"
    pending = _cookie(r, PENDING_COOKIE)
    headers = {"Cookie": f"{PENDING_COOKIE}={pending}"}
    shown = await client.get("/v1/auth/google/pending", headers=headers)
    assert shown.json() == {"email": email, "name": "Mona Adel"}
    body = {"name": "Mona Adel", "organization": {"name": "Shop", "type": "buyer"}}
    made = await client.post("/v1/auth/google/register", json=body, headers=headers)
    assert made.status_code == 201, made.text
    client.cookies.clear()
    user_id = decode_token(made.json()["access_token"]).user_id
    row = (
        await db_session.execute(
            select(Users.email, Users.email_verified_at).where(Users.id == user_id)
        )
    ).one()
    assert row.email == email and row.email_verified_at is not None
    assert await db_session.scalar(
        select(Memberships.role).where(Memberships.user_id == user_id)
    )
    # Used once.
    again = await client.get("/v1/auth/google/pending", headers=headers)
    assert (again.status_code, again.json()["code"]) == (404, "google_expired")


@pytest.mark.parametrize(
    ("claims", "code"),
    [
        ({"email_verified": False}, "email"),
        ({"email": "someone@company.example"}, "email"),
        ({"nonce": "other"}, "failed"),
        ({"aud": "other.apps.googleusercontent.com"}, "failed"),
        ({"iss": "https://evil.example"}, "failed"),
        ({"exp": 1}, "failed"),
    ],
)
async def test_unacceptable_identities_are_refused(client, fake, claims, code):
    query, cookie = await _begin(client, fake, _email(), **claims)
    r = await _finish(client, query["state"], cookie)
    assert r.headers["location"] == f"/login?google={code}"
    assert _cookie(r, "__Host-packly_rt") is None
    assert not _cookie(r, PENDING_COOKIE)


async def test_state_is_bound_to_the_browser_and_used_once(client, fake):
    query, cookie = await _begin(client, fake, _email())
    other = await _finish(client, query["state"], "another-browser")
    assert other.headers["location"] == "/login?google=failed"
    assert fake.requests == []
    first = await _finish(client, query["state"], cookie)
    assert first.headers["location"].startswith("/register")
    replay = await _finish(client, query["state"], cookie)
    assert replay.headers["location"] == "/login?google=failed"
    assert len(fake.requests) == 1


async def test_cancel_and_provider_error(client, fake):
    query, cookie = await _begin(client, fake, _email())
    r = await _finish(client, query["state"], cookie, error="access_denied")
    assert r.headers["location"] == "/login?google=cancelled"
    fake.status = 400
    r = await _finish(client, query["state"], cookie)
    assert r.headers["location"] == "/login?google=failed"


@pytest.mark.parametrize(
    "raw", ["//evil.example", "/\\evil.example", "https://evil.example", "/a\r\nb", ""]
)
def test_return_target_stays_on_this_site(raw):
    assert google.safe_next(raw) == "/"


def test_configuration_needs_both_values():
    base = get_settings().model_dump()
    base.pop("google_client_secret")
    with pytest.raises(ConfigError, match="set together"):
        Settings(**{**base, "google_client_id": CLIENT})
