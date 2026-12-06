"""app/secret_box.py: AES-GCM for the stored TOTP secret (ADR-013 amendment, 2026-12-06)."""

from __future__ import annotations

import pytest

from app import secret_box
from tests.conftest import TOKEN_SECRET as KEY

PLAIN = "TESTTESTTESTTESTTESTTESTTESTTEST"


def test_it_round_trips_and_hides_the_plain_text() -> None:
    stored = secret_box.encrypt(PLAIN, KEY)
    assert stored.startswith("v1:") and PLAIN not in stored
    assert secret_box.is_encrypted(stored) and not secret_box.is_encrypted(PLAIN)
    assert secret_box.decrypt(stored, KEY) == PLAIN


def test_each_encryption_differs() -> None:
    assert secret_box.encrypt(PLAIN, KEY) != secret_box.encrypt(PLAIN, KEY)


def test_a_stored_value_fits_the_column() -> None:
    assert len(secret_box.encrypt("A" * 64, KEY)) <= 256


@pytest.mark.parametrize(
    "stored",
    ["", PLAIN, "v1:", "v1:!!!", "v1:AAAA", "v2:" + "A" * 40],
)
def test_a_bad_value_is_unreadable(stored: str) -> None:
    with pytest.raises(secret_box.SecretUnreadableError):
        secret_box.decrypt(stored, KEY)


def test_another_key_cannot_open_it() -> None:
    stored = secret_box.encrypt(PLAIN, KEY)
    with pytest.raises(secret_box.SecretUnreadableError):
        secret_box.decrypt(stored, KEY + "x")


def test_a_changed_value_is_refused() -> None:
    stored = secret_box.encrypt(PLAIN, KEY)
    flipped = stored[:-2] + ("AA" if stored[-2:] != "AA" else "BB")
    with pytest.raises(secret_box.SecretUnreadableError):
        secret_box.decrypt(flipped, KEY)


def test_the_error_never_carries_the_value() -> None:
    stored = secret_box.encrypt(PLAIN, KEY)
    with pytest.raises(secret_box.SecretUnreadableError) as err:
        secret_box.decrypt(stored, "other-key-other-key-other-key-00")
    assert PLAIN not in str(err.value) and stored not in str(err.value)
