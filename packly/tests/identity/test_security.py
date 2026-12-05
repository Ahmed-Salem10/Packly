"""Access-token claims (T1) and refresh-token helpers. DB-free."""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from packly.core.config import get_settings
from packly.core.security import (
    TOKEN_AUDIENCE,
    TOKEN_ISSUER,
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_refresh_token,
    verify_refresh_token,
)


def _secret() -> str:
    return get_settings().jwt_secret_key.get_secret_value()


def _claims(**overrides) -> dict:
    now = datetime.now(UTC)
    claims = {
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
        "sub": str(uuid.uuid4()),
        "sid": str(uuid.uuid4()),
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "jti": str(uuid.uuid4()),
    }
    claims.update(overrides)
    return {k: v for k, v in claims.items() if v is not None}


def _sign(claims: dict, key: str | None = None, alg: str = "HS256") -> str:
    return jwt.encode(claims, key if key is not None else _secret(), algorithm=alg)


def test_access_token_carries_exactly_the_documented_claims():
    user_id, session_id = uuid.uuid4(), uuid.uuid4()
    token = create_access_token(user_id, session_id)
    raw = jwt.decode(token, options={"verify_signature": False})
    assert set(raw) == {"iss", "aud", "sub", "sid", "type", "iat", "exp", "jti"}
    assert raw["iss"] == "packly" and raw["aud"] == "packly-api"
    assert raw["type"] == "access"
    assert uuid.UUID(raw["jti"]).version == 4
    assert "org" not in raw and "role" not in raw

    claims = decode_token(token)
    assert claims.user_id == user_id
    assert claims.session_id == session_id


def test_each_token_has_a_fresh_jti():
    a = jwt.decode(
        create_access_token(uuid.uuid4(), uuid.uuid4()),
        options={"verify_signature": False},
    )
    b = jwt.decode(
        create_access_token(uuid.uuid4(), uuid.uuid4()),
        options={"verify_signature": False},
    )
    assert a["jti"] != b["jti"]


def test_valid_hand_built_token_is_accepted():
    claims = _claims()
    assert decode_token(_sign(claims)).session_id == uuid.UUID(claims["sid"])


def test_expired_token_rejected():
    token = create_access_token(uuid.uuid4(), uuid.uuid4(), ttl=-1)
    with pytest.raises(TokenError, match="expired"):
        decode_token(token)


@pytest.mark.parametrize("missing", ["sid", "sub", "iss", "aud", "type", "exp", "iat"])
def test_missing_claim_rejected(missing):
    claims = _claims()
    del claims[missing]
    with pytest.raises(TokenError):
        decode_token(_sign(claims))


@pytest.mark.parametrize(
    "override",
    [
        {"iss": "someone-else"},
        {"aud": "other-api"},
        {"type": "refresh"},
        {"sid": "not-a-uuid"},
        {"sub": "not-a-uuid"},
    ],
)
def test_wrong_claim_value_rejected(override):
    with pytest.raises(TokenError):
        decode_token(_sign(_claims(**override)))


@pytest.mark.parametrize("bad", ["", "abc", "a.b.c"])
def test_garbage_token_rejected(bad):
    with pytest.raises(TokenError):
        decode_token(bad)


def test_token_signed_with_other_key_rejected():
    with pytest.raises(TokenError):
        decode_token(_sign(_claims(), key="x" * 40))


def test_alg_none_rejected():
    forged = jwt.encode(_claims(), None, algorithm="none")
    with pytest.raises(TokenError):
        decode_token(forged)


def test_other_hmac_algorithm_rejected():
    with pytest.raises(TokenError):
        decode_token(_sign(_claims(), alg="HS512"))


def test_refresh_token_hashing():
    token = create_refresh_token()
    token_hash = hash_refresh_token(token)
    assert token != token_hash
    assert len(token) == 64
    assert len(token_hash) == 64
    assert verify_refresh_token(token, token_hash)
    assert not verify_refresh_token(token + "x", token_hash)
    assert create_refresh_token() != token
