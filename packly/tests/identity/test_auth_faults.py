"""Database failures during authentication: T4 (layer 1) and T23 (refresh,
logout). Connectivity failures give 503 without ``WWW-Authenticate`` and
without ``Set-Cookie`` (the browser keeps its cookie); anything else is a 500.
"""

import pytest
from sqlalchemy import exc as sa_exc

from packly.core.db_errors import is_db_unavailable
from packly.modules.identity.repository import SessionRepository
from tests.identity.auth_helpers import bearer, logout, refresh


class _Orig(Exception):
    pass


def _dbapi(cls, invalidated: bool = False):
    return cls("SELECT 1", {}, _Orig("boom"), connection_invalidated=invalidated)


UNAVAILABLE = {
    "OSError": lambda: OSError("down"),
    "ConnectionRefusedError": lambda: ConnectionRefusedError("refused"),
    "TimeoutError": lambda: TimeoutError("slow"),
    "sa.TimeoutError": lambda: sa_exc.TimeoutError("pool exhausted"),
    "OperationalError": lambda: _dbapi(sa_exc.OperationalError),
    "InterfaceError": lambda: _dbapi(sa_exc.InterfaceError),
    "DBAPIError(invalidated)": lambda: _dbapi(sa_exc.DBAPIError, invalidated=True),
}
INTERNAL = {
    "ProgrammingError": lambda: _dbapi(sa_exc.ProgrammingError),
    "DataError": lambda: _dbapi(sa_exc.DataError),
    "DBAPIError": lambda: _dbapi(sa_exc.DBAPIError),
    "RuntimeError": lambda: RuntimeError("bug"),
}


@pytest.mark.parametrize("name", sorted(UNAVAILABLE))
def test_classification_unavailable(name):
    assert is_db_unavailable(UNAVAILABLE[name]())


@pytest.mark.parametrize("name", sorted(INTERNAL))
def test_classification_internal(name):
    assert not is_db_unavailable(INTERNAL[name]())


def _raising(factory):
    async def fail(*args, **kwargs):
        raise factory()

    return fail


# ───────────────────────── layer 1 (T4) ─────────────────────────
@pytest.mark.parametrize("name", sorted(UNAVAILABLE))
async def test_layer1_outage_is_503(client, make_user, sign_in, monkeypatch, name):
    issued = await sign_in(await make_user())
    monkeypatch.setattr(
        SessionRepository, "is_session_live", _raising(UNAVAILABLE[name])
    )
    r = await client.get("/v1/me", headers=bearer(issued.access_token))
    assert r.status_code == 503
    assert r.json()["code"] == "service_unavailable"
    assert "www-authenticate" not in r.headers


@pytest.mark.parametrize("name", sorted(INTERNAL))
async def test_layer1_bug_is_500(
    internal_client, make_user, sign_in, monkeypatch, name
):
    issued = await sign_in(await make_user())
    monkeypatch.setattr(SessionRepository, "is_session_live", _raising(INTERNAL[name]))
    r = await internal_client.get("/v1/me", headers=bearer(issued.access_token))
    assert r.status_code == 500
    assert r.json()["code"] == "internal_error"


# ───────────────────────── refresh and logout (T23) ─────────────────────────
@pytest.mark.parametrize("name", sorted(UNAVAILABLE))
async def test_refresh_outage_is_503_and_keeps_the_cookie(
    client, make_user, sign_in, monkeypatch, name
):
    issued = await sign_in(await make_user())
    with monkeypatch.context() as patch:
        patch.setattr(SessionRepository, "find_token", _raising(UNAVAILABLE[name]))
        r = await refresh(client, issued.refresh_token)
    assert r.status_code == 503
    assert r.json()["code"] == "service_unavailable"
    assert "set-cookie" not in r.headers
    assert "www-authenticate" not in r.headers
    # The token was not consumed: it still works once the database is back.
    assert (await refresh(client, issued.refresh_token)).status_code == 200


async def test_refresh_outage_mid_transaction_keeps_the_token(
    client, make_user, sign_in, monkeypatch
):
    """Failure after the locks (at insert time): the transaction rolls back."""
    issued = await sign_in(await make_user())
    with monkeypatch.context() as patch:
        patch.setattr(
            SessionRepository, "create_token", _raising(UNAVAILABLE["OperationalError"])
        )
        r = await refresh(client, issued.refresh_token)
    assert r.status_code == 503
    assert "set-cookie" not in r.headers
    assert (await refresh(client, issued.refresh_token)).status_code == 200


@pytest.mark.parametrize("name", sorted(UNAVAILABLE))
async def test_logout_outage_is_503_and_keeps_the_cookie(
    client, make_user, sign_in, monkeypatch, name
):
    issued = await sign_in(await make_user())
    with monkeypatch.context() as patch:
        patch.setattr(SessionRepository, "find_token", _raising(UNAVAILABLE[name]))
        r = await logout(client, issued.refresh_token)
    assert r.status_code == 503
    assert "set-cookie" not in r.headers
    assert (await refresh(client, issued.refresh_token)).status_code == 200


async def test_refresh_bug_is_500_without_cookie_change(
    internal_client, make_user, sign_in, monkeypatch
):
    issued = await sign_in(await make_user())
    monkeypatch.setattr(
        SessionRepository, "find_token", _raising(INTERNAL["RuntimeError"])
    )
    internal_client.cookies.clear()
    r = await internal_client.post(
        "/v1/auth/refresh",
        headers={"Cookie": f"__Host-packly_rt={issued.refresh_token}"},
    )
    assert r.status_code == 500
    assert "set-cookie" not in r.headers
