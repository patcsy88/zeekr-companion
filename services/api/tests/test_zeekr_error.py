"""The reply summary and the summarising client: no network, canary values only."""

from __future__ import annotations

from typing import Any

import pytest

from app.adapters import zeekr_error
from app.adapters.zeekr_error import build_client_class, describe, failure_hint, reply_summary

CANARY = "CANARY-VALUE-9f3a"


def test_summary_of_a_json_reply_has_flag_code_and_key_names_only() -> None:
    reply = {"success": False, "code": "079025", "msg": f"bad {CANARY}", "data": {"x": CANARY}}
    text = reply_summary(reply)
    assert text == "reply success=false, code 079025, keys: code, data, msg, success"
    assert CANARY not in text


def test_summary_of_a_reply_without_the_flag() -> None:
    assert (
        reply_summary({"errCode": 40100}) == "reply success missing, errCode 40100, keys: errCode"
    )


def test_summary_ignores_a_code_that_is_not_digits_or_is_a_bool() -> None:
    text = reply_summary({"success": False, "code": f"x{CANARY}", "errCode": True})
    assert "code " not in text and CANARY not in text


def test_summary_drops_key_names_that_are_not_plain_words() -> None:
    text = reply_summary({"success": False, f"a b {CANARY}": 1, "tok-en": 2})
    assert text == "reply success=false, keys: success"


def test_summary_caps_the_number_of_key_names() -> None:
    reply: dict[str, Any] = {f"k{i:02d}": i for i in range(20)}
    text = reply_summary(reply)
    assert text.endswith(", ...") and "k11" in text and "k12" not in text


def test_summary_of_a_non_json_reply_gives_the_http_status() -> None:
    reply = {"success": False, "error": f"Invalid JSON {CANARY}", "status_code": 403}
    assert reply_summary(reply) == "reply was not JSON, HTTP 403"


def test_summary_of_a_non_json_reply_with_odd_status() -> None:
    reply = {"success": False, "error": "x", "status_code": CANARY}
    assert reply_summary(reply) == "reply was not JSON"


def test_summary_of_something_that_is_not_an_object() -> None:
    assert reply_summary(["a"]) == "reply was list, not an object"
    assert reply_summary(None) == "reply was NoneType, not an object"


def test_failure_hint_appends_the_summary_when_present() -> None:
    exc = RuntimeError("x")
    exc.reply_summary = "reply success=false"  # type: ignore[attr-defined]
    assert failure_hint(exc) == "reply success=false"
    exc.reply_summary = 5  # type: ignore[attr-defined]
    assert failure_hint(exc) == "no known code or message found"


class _Reply:
    def __init__(self, reply: object) -> None:
        self.reply = reply
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, client: Any, url: str, body: dict[str, Any]) -> object:
        self.calls.append((url, body))
        return self.reply


def _client(monkeypatch: pytest.MonkeyPatch, reply: object) -> tuple[Any, _Reply]:
    from zeekr_ev_api import network  # type: ignore[import-untyped]

    fake = _Reply(reply)
    monkeypatch.setattr(network, "customPost", fake)
    cls = build_client_class()
    client = cls.__new__(cls)
    client.usercenter_host = "https://host.example.test/"
    client.username = f"{CANARY}@example.test"
    return client, fake


def test_failed_user_check_keeps_the_summary_and_never_the_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, fake = _client(monkeypatch, {"success": False, "code": "12345", "msg": CANARY})
    with pytest.raises(Exception) as caught:
        client._check_user()
    exc = caught.value
    assert type(exc).__name__ == "AuthException" and str(exc) == "User check failed"
    line = describe(exc)
    assert "AuthException in _check_user." in line and "reply success=false, code 12345" in line
    assert CANARY not in line
    assert len(fake.calls) == 1 and fake.calls[0][1]["checkType"] == "1"


def test_successful_user_check_raises_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    client, fake = _client(monkeypatch, {"success": True})
    client._check_user()
    assert len(fake.calls) == 1


def test_a_reply_that_is_not_an_object_fails_the_check(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = _client(monkeypatch, "oops")
    with pytest.raises(Exception, match="User check failed") as caught:
        client._check_user()
    assert "not an object" in caught.value.reply_summary  # type: ignore[attr-defined]


def test_the_plain_client_is_returned_when_the_library_has_no_check_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from zeekr_ev_api import client as library

    monkeypatch.delattr(library.ZeekrClient, "_check_user")
    assert build_client_class() is library.ZeekrClient


def test_the_summary_name_is_a_plain_attribute() -> None:
    assert zeekr_error.REPLY_SUMMARY_ATTRIBUTE == "reply_summary"
