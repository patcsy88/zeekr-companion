"""Encrypts the owner's TOTP secret at rest (ADR-013 amendment, owner approved 2026-12-06).

AES-256-GCM. The key comes from `TOKEN_SECRET` through HKDF with its own label, so the signing key
and this key differ. A stored value reads `v1:` then the URL-safe base64 of nonce + ciphertext. The
key lives in `.env` next to the database, so this protects a database dump or a database-only leak,
not a host where both are readable. Changing `TOKEN_SECRET` makes stored values unreadable; the
recovery codes (stored as hashes) and `set_mfa` still work.
"""

from __future__ import annotations

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PREFIX = "v1:"
_INFO = b"zeekr-companion owner_mfa secret v1"
_NONCE_BYTES = 12


class SecretUnreadableError(Exception):
    """The stored value is not a value this key can open. No value is carried in the message."""


def _key(token_secret: str) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO).derive(
        token_secret.encode()
    )


def encrypt(plain: str, token_secret: str) -> str:
    nonce = os.urandom(_NONCE_BYTES)
    sealed = AESGCM(_key(token_secret)).encrypt(nonce, plain.encode(), None)
    return PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode()


def is_encrypted(stored: str) -> bool:
    return stored.startswith(PREFIX)


def decrypt(stored: str, token_secret: str) -> str:
    if not is_encrypted(stored):
        raise SecretUnreadableError("not an encrypted value")
    try:
        raw = base64.urlsafe_b64decode(stored[len(PREFIX) :].encode())
        return (
            AESGCM(_key(token_secret))
            .decrypt(raw[:_NONCE_BYTES], raw[_NONCE_BYTES:], None)
            .decode()
        )
    except (InvalidTag, ValueError):
        raise SecretUnreadableError("cannot be opened with this key") from None
