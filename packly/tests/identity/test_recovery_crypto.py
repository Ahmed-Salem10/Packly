"""Sealing of refresh successors (T31, part of T27). DB-free."""

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import SecretStr

from packly.core import recovery_crypto as rc
from packly.core.config import get_settings
from packly.core.security import create_refresh_token, hash_refresh_token


def _ids():
    return uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _seal(parent, successor, sid, pid, cid, expires):
    return rc.seal_successor(
        parent_token=parent,
        successor_token=successor,
        session_id=sid,
        parent_id=pid,
        successor_id=cid,
        expires_at=expires,
    )


def _open(sealed, parent, successor, sid, pid, cid, expires, **override):
    args = {
        "parent_token": parent,
        "ciphertext": sealed.ciphertext,
        "nonce": sealed.nonce,
        "version": sealed.version,
        "session_id": sid,
        "parent_id": pid,
        "successor_id": cid,
        "expires_at": expires,
        "successor_hash": hash_refresh_token(successor),
    }
    args.update(override)
    return rc.open_successor(**args)


@pytest.fixture
def case():
    parent, successor = create_refresh_token(), create_refresh_token()
    sid, pid, cid = _ids()
    expires = datetime.now(UTC) + timedelta(seconds=30)
    sealed = _seal(parent, successor, sid, pid, cid, expires)
    return parent, successor, sid, pid, cid, expires, sealed


def test_round_trip(case):
    parent, successor, sid, pid, cid, expires, sealed = case
    assert sealed.version == 1
    assert len(sealed.nonce) == 12
    assert successor.encode() not in sealed.ciphertext
    assert _open(sealed, parent, successor, sid, pid, cid, expires) == successor


def test_construction_matches_the_specification(case):
    """Independent re-derivation with the documented labels (design 7.3)."""
    parent, successor, sid, pid, cid, expires, sealed = case
    secret = get_settings().jwt_secret_key.get_secret_value().encode()
    pepper = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"packly/refresh-recovery/pepper-salt/v1",
        info=b"packly/refresh-recovery/pepper/v1",
    ).derive(secret)
    key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=pepper,
        info=b"packly/refresh-recovery/key/v1" + sid.bytes + pid.bytes + cid.bytes,
    ).derive(parent.encode())
    micros = int(
        (expires - datetime(1970, 1, 1, tzinfo=UTC)) / timedelta(microseconds=1)
    )
    aad = (
        b"packly/refresh-recovery/aad/v1"
        + sid.bytes
        + pid.bytes
        + cid.bytes
        + micros.to_bytes(8, "big", signed=True)
    )
    assert (
        AESGCM(key).decrypt(sealed.nonce, sealed.ciphertext, aad) == successor.encode()
    )


def test_two_seals_use_different_nonces(case):
    parent, successor, sid, pid, cid, expires, sealed = case
    again = _seal(parent, successor, sid, pid, cid, expires)
    assert again.nonce != sealed.nonce
    assert again.ciphertext != sealed.ciphertext


@pytest.mark.parametrize("field", ["session_id", "parent_id", "successor_id"])
def test_changed_id_fails(case, field):
    parent, successor, sid, pid, cid, expires, sealed = case
    with pytest.raises(rc.RecoveryOpenError):
        _open(
            sealed, parent, successor, sid, pid, cid, expires, **{field: uuid.uuid4()}
        )


def test_changed_expiry_fails(case):
    parent, successor, sid, pid, cid, expires, sealed = case
    with pytest.raises(rc.RecoveryOpenError):
        _open(
            sealed,
            parent,
            successor,
            sid,
            pid,
            cid,
            expires,
            expires_at=expires + timedelta(microseconds=1),
        )


def test_wrong_parent_token_fails(case):
    parent, successor, sid, pid, cid, expires, sealed = case
    with pytest.raises(rc.RecoveryOpenError):
        _open(
            sealed,
            parent,
            successor,
            sid,
            pid,
            cid,
            expires,
            parent_token=create_refresh_token(),
        )


def test_corrupted_ciphertext_fails(case):
    parent, successor, sid, pid, cid, expires, sealed = case
    body = bytearray(sealed.ciphertext)
    body[0] ^= 1
    with pytest.raises(rc.RecoveryOpenError):
        _open(sealed, parent, successor, sid, pid, cid, expires, ciphertext=bytes(body))


def test_altered_tag_fails(case):
    parent, successor, sid, pid, cid, expires, sealed = case
    body = bytearray(sealed.ciphertext)
    body[-1] ^= 0x80
    with pytest.raises(rc.RecoveryOpenError):
        _open(sealed, parent, successor, sid, pid, cid, expires, ciphertext=bytes(body))


@pytest.mark.parametrize("nonce", [b"", b"\x00" * 11, b"\x00" * 13])
def test_bad_nonce_length_fails(case, nonce):
    parent, successor, sid, pid, cid, expires, sealed = case
    with pytest.raises(rc.RecoveryOpenError):
        _open(sealed, parent, successor, sid, pid, cid, expires, nonce=nonce)


def test_altered_nonce_fails(case):
    parent, successor, sid, pid, cid, expires, sealed = case
    with pytest.raises(rc.RecoveryOpenError):
        _open(sealed, parent, successor, sid, pid, cid, expires, nonce=os.urandom(12))


@pytest.mark.parametrize("version", [0, 2])
def test_unknown_version_fails(case, version):
    parent, successor, sid, pid, cid, expires, sealed = case
    with pytest.raises(rc.RecoveryOpenError):
        _open(sealed, parent, successor, sid, pid, cid, expires, version=version)


def test_hash_mismatch_fails(case):
    parent, successor, sid, pid, cid, expires, sealed = case
    with pytest.raises(rc.RecoveryOpenError):
        _open(
            sealed,
            parent,
            successor,
            sid,
            pid,
            cid,
            expires,
            successor_hash=hash_refresh_token(create_refresh_token()),
        )


def test_server_secret_rotation_invalidates(case, monkeypatch):
    parent, successor, sid, pid, cid, expires, sealed = case
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr("r" * 48))
    with pytest.raises(rc.RecoveryOpenError):
        _open(sealed, parent, successor, sid, pid, cid, expires)


def test_error_carries_no_detail(case):
    parent, successor, sid, pid, cid, expires, sealed = case
    with pytest.raises(rc.RecoveryOpenError) as exc:
        _open(sealed, parent, successor, sid, pid, cid, expires, version=9)
    assert str(exc.value) == ""
    assert exc.value.__cause__ is None


def test_naive_expiry_is_refused():
    with pytest.raises(ValueError):
        rc.expiry_micros(datetime(2030, 1, 1))
