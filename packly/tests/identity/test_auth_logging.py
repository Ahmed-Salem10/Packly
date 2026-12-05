"""T19: authentication logs contain nothing the logging policy forbids
(design 10.1): no tokens or token hashes, no jti, no user id, no LIVE
session id, no email address, no rejected Origin value.

Both channels are captured: structlog events and the standard library logger.
The test also checks that the expected events were seen, so it cannot pass
by capturing nothing.
"""

import logging
import uuid

import jwt
from structlog.testing import capture_logs

from packly.core.security import hash_refresh_token
from packly.modules.identity.repository import SessionRepository
from tests.identity.auth_helpers import bearer, cookie_value, logout, refresh


async def test_auth_flows_log_no_forbidden_values(
    client, bare_client, db_session, make_user, sign_in, caplog, monkeypatch
):
    caplog.set_level(logging.DEBUG)
    user = await make_user()
    user_id, email = str(user.id), user.email
    forbidden: list[str] = [user_id, email]

    with capture_logs() as events:
        live = await sign_in(user)  # stays live until the end
        doomed = await sign_in(user)  # replayed, then reused (revoked)

        first = await refresh(client, doomed.refresh_token)
        successor = cookie_value(first)
        replay = await refresh(client, doomed.refresh_token)
        assert replay.status_code == 200
        # Close the window, then reuse: the session is revoked.
        from sqlalchemy import update

        from packly.modules.identity.models import RefreshTokens

        await db_session.execute(
            update(RefreshTokens)
            .where(RefreshTokens.session_id == doomed.session_id)
            .values(
                recovery_ciphertext=None,
                recovery_nonce=None,
                recovery_expires_at=None,
                recovery_version=None,
            )
        )
        await db_session.commit()
        assert (await refresh(client, doomed.refresh_token)).status_code == 401

        third = await sign_in(user)
        assert (await logout(client, third.refresh_token)).status_code == 204

        rejected = await bare_client.post(
            "/v1/auth/refresh", headers={"Origin": "https://leak-q7zk.example"}
        )
        assert rejected.status_code == 403

        async def down(*args, **kwargs):
            raise OSError("database down")

        with monkeypatch.context() as patch:
            patch.setattr(SessionRepository, "is_session_live", down)
            outage = await client.get("/v1/me", headers=bearer(live.access_token))
        assert outage.status_code == 503

    for issued in (live, doomed, third):
        forbidden += [
            issued.access_token,
            issued.refresh_token,
            hash_refresh_token(issued.refresh_token),
            jwt.decode(issued.access_token, options={"verify_signature": False})["jti"],
        ]
    forbidden += [
        successor,
        hash_refresh_token(successor),
        first.json()["access_token"],
        str(live.session_id),  # live sessions are never named
        "leak-q7zk",
    ]

    text = repr(events) + "\n" + caplog.text
    for value in forbidden:
        assert value not in text, "forbidden value found in logs"

    names = {e["event"] for e in events}
    assert {
        "auth.signed_in",
        "auth.refreshed",
        "auth.refresh_replayed",
        "auth.refresh_reuse",
        "auth.session_revoked",
        "auth.logged_out",
        "auth.csrf_rejected",
        "auth.unavailable",
    } <= names
    # Revoked sessions may be named (security events only).
    reuse = [e for e in events if e["event"] == "auth.refresh_reuse"]
    assert reuse[0]["session_id"] == str(doomed.session_id)
    replayed = [e for e in events if e["event"] == "auth.refresh_replayed"]
    assert set(replayed[0]) == {"event", "log_level"}
    uuid.UUID(reuse[0]["session_id"])
