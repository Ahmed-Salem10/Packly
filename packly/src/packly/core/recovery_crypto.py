"""Sealing of refresh-token successors for idempotent recovery (design 7.3).

Version 1, exactly as specified in the Step 2.1 design:

* pepper ``P = HKDF-SHA256(JWT_SECRET_KEY, salt=PEPPER_SALT, info=PEPPER_INFO)``
* key ``K = HKDF-SHA256(parent_token, salt=P, info=KEY_INFO || session_id ||
  parent_id || successor_id)``
* ``AES-256-GCM(K, nonce=os.urandom(12), plaintext=successor_token,
  aad=AAD_PREFIX || session_id || parent_id || successor_id || expiry_us)``

Every primitive comes from the PyCA ``cryptography`` package (D24). A key is
used for exactly one message: one successor per parent token is enforced by
the database (unique ``parent_id``), and the successor id is part of the key
derivation. ``open_successor`` never says *why* opening failed; callers treat
every failure as confirmed reuse.
"""

import hmac
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from packly.core.config import get_settings
from packly.core.security import hash_refresh_token

RECOVERY_VERSION = 1
NONCE_BYTES = 12
KEY_BYTES = 32

PEPPER_SALT = b"packly/refresh-recovery/pepper-salt/v1"
PEPPER_INFO = b"packly/refresh-recovery/pepper/v1"
KEY_INFO = b"packly/refresh-recovery/key/v1"
AAD_PREFIX = b"packly/refresh-recovery/aad/v1"

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class RecoveryOpenError(Exception):
    """The sealed successor could not be opened. Deliberately carries no detail."""


@dataclass(frozen=True)
class SealedSuccessor:
    ciphertext: bytes
    nonce: bytes
    version: int


def _pepper(secret: str) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=KEY_BYTES,
        salt=PEPPER_SALT,
        info=PEPPER_INFO,
    ).derive(secret.encode("utf-8"))


def _key(
    parent_token: str,
    secret: str,
    session_id: uuid.UUID,
    parent_id: uuid.UUID,
    successor_id: uuid.UUID,
) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=KEY_BYTES,
        salt=_pepper(secret),
        info=KEY_INFO + session_id.bytes + parent_id.bytes + successor_id.bytes,
    ).derive(parent_token.encode("utf-8"))


def expiry_micros(expires_at: datetime) -> int:
    """Microseconds since the Unix epoch (UTC) of an aware datetime."""
    if expires_at.tzinfo is None:
        raise ValueError("expires_at must be timezone-aware")
    delta = expires_at - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def _aad(
    session_id: uuid.UUID,
    parent_id: uuid.UUID,
    successor_id: uuid.UUID,
    expires_at: datetime,
) -> bytes:
    return (
        AAD_PREFIX
        + session_id.bytes
        + parent_id.bytes
        + successor_id.bytes
        + expiry_micros(expires_at).to_bytes(8, "big", signed=True)
    )


def _secret() -> str:
    return get_settings().jwt_secret_key.get_secret_value()


def seal_successor(
    *,
    parent_token: str,
    successor_token: str,
    session_id: uuid.UUID,
    parent_id: uuid.UUID,
    successor_id: uuid.UUID,
    expires_at: datetime,
) -> SealedSuccessor:
    key = _key(parent_token, _secret(), session_id, parent_id, successor_id)
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(
        nonce,
        successor_token.encode("utf-8"),
        _aad(session_id, parent_id, successor_id, expires_at),
    )
    return SealedSuccessor(ciphertext=ciphertext, nonce=nonce, version=RECOVERY_VERSION)


def open_successor(
    *,
    parent_token: str,
    ciphertext: bytes,
    nonce: bytes,
    version: int,
    session_id: uuid.UUID,
    parent_id: uuid.UUID,
    successor_id: uuid.UUID,
    expires_at: datetime,
    successor_hash: str,
) -> str:
    """Return the successor token, or raise RecoveryOpenError (no detail)."""
    if version != RECOVERY_VERSION or len(nonce) != NONCE_BYTES:
        raise RecoveryOpenError
    try:
        key = _key(parent_token, _secret(), session_id, parent_id, successor_id)
        plaintext = AESGCM(key).decrypt(
            nonce,
            bytes(ciphertext),
            _aad(session_id, parent_id, successor_id, expires_at),
        )
        token = plaintext.decode("utf-8")
    except (InvalidTag, ValueError, UnicodeDecodeError):
        raise RecoveryOpenError from None
    if not hmac.compare_digest(hash_refresh_token(token), successor_hash):
        raise RecoveryOpenError
    return token
