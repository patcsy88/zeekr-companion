"""Where a Zeekr library call failed, described without any text the server sent.

Shared by the login check and the live adapter. Nothing here makes a network call. The output is
an exception class name, a library function and line, and digits that follow a key named like
`code`, plus phrases from our own fixed list. No message text is ever copied.
"""

from __future__ import annotations

import re
import traceback
from typing import Any

LIBRARY_PACKAGE = "zeekr_ev_api"
STAGE_ATTRIBUTE = "stage"  # set by our client subclass, which sits outside the library


def failing_stage(exc: BaseException) -> str:
    """Where in the library the exception came from: function name and line, never any text.

    The login runs a fixed chain of steps, so the innermost library function says which step
    failed (for example `_check_user`, `_do_login_request` or `_bearer_login`).
    """
    found = "unknown"
    for frame, line in traceback.walk_tb(exc.__traceback__):
        module = str(frame.f_globals.get("__name__", ""))
        if module == LIBRARY_PACKAGE or module.startswith(LIBRARY_PACKAGE + "."):
            found = f"{frame.f_code.co_name} (line {line})"
    if found == "unknown":
        named = getattr(exc, STAGE_ATTRIBUTE, "")
        if isinstance(named, str) and re.fullmatch(r"[A-Za-z0-9_]{1,40}", named):
            return named
    return found


KNOWN_MESSAGES = (
    "Signature authentication failed",
    "Decrypt X-VIN failed",
    "Invalid access key",
    "Token expired",
)
_CODE_PATTERN = re.compile(
    r"""["']?(?:code|errCode|errorCode|resultCode|status)["']?\s*[:=]\s*["']?(\d{3,7})["']?(?![\w-])"""
)


REPLY_SUMMARY_ATTRIBUTE = "reply_summary"
_KEY_NAME = re.compile(r"[A-Za-z0-9_]{1,30}")
_CODE_KEYS = ("code", "errCode", "errorCode", "resultCode")
_MAX_KEYS = 12


def reply_summary(reply: object) -> str:
    """What shape Zeekr's reply had, never what it said (ADR-009 amendment, 2026-12-03).

    Kept: whether `success` was true, false or missing; the HTTP status when the body was not
    JSON; a code only when it is 3 to 7 digits; and top-level key names that are plain words.
    Never kept: any value other than those, so no message text, account, address or token.
    """
    if not isinstance(reply, dict):
        return f"reply was {type(reply).__name__}, not an object"
    if reply.get("success") is False and "status_code" in reply and "error" in reply:
        status = reply.get("status_code")
        return (
            f"reply was not JSON, HTTP {status}"
            if isinstance(status, int)
            else "reply was not JSON"
        )
    flag = reply.get("success", None)
    parts = [f"success={str(flag).lower()}" if isinstance(flag, bool) else "success missing"]
    for key in _CODE_KEYS:
        value = reply.get(key)
        if isinstance(value, bool) or not isinstance(value, int | str):
            continue
        if re.fullmatch(r"\d{3,7}", str(value)):
            parts.append(f"{key} {value}")
            break
    keys = sorted(k for k in reply if isinstance(k, str) and _KEY_NAME.fullmatch(k))
    if keys:
        shown = ", ".join(keys[:_MAX_KEYS]) + (", ..." if len(keys) > _MAX_KEYS else "")
        parts.append(f"keys: {shown}")
    return "reply " + ", ".join(parts)


def build_client_class() -> Any:
    """The library client with one change: a failed user check keeps `reply_summary`.

    It makes the same single call as the library and raises the same exception. If the library
    has no `_check_user` (a different version), the plain client is returned unchanged.
    """
    from zeekr_ev_api import const, network  # type: ignore[import-untyped]
    from zeekr_ev_api.client import ZeekrClient  # type: ignore[import-untyped]
    from zeekr_ev_api.exceptions import AuthException  # type: ignore[import-untyped]

    if not hasattr(ZeekrClient, "_check_user"):
        return ZeekrClient

    class SummarisingClient(ZeekrClient):  # type: ignore[misc]
        def _check_user(self) -> None:
            reply = network.customPost(
                self,
                f"{self.usercenter_host}{const.CHECKUSER_URL}",
                {"email": self.username, "checkType": "1"},
            )
            if not (isinstance(reply, dict) and reply.get("success", False)):
                error = AuthException("User check failed")
                setattr(error, STAGE_ATTRIBUTE, "_check_user")
                setattr(error, REPLY_SUMMARY_ATTRIBUTE, reply_summary(reply))
                raise error

    return SummarisingClient


def failure_hint(exc: BaseException) -> str:
    """A server error number and a known phrase from the exception text, or nothing.

    The text can hold tokens, so nothing from it is copied except digits that follow a key named
    like `code`, and a phrase is printed from our own fixed list, never from the text itself.
    """
    text = str(exc)
    codes: list[str] = []
    for match in _CODE_PATTERN.finditer(text):
        if match.group(1) not in codes:
            codes.append(match.group(1))
    phrases = [phrase for phrase in KNOWN_MESSAGES if phrase.lower() in text.lower()]
    parts = []
    if codes:
        parts.append("code " + ", ".join(codes[:3]))
    if phrases:
        parts.append("message matches: " + "; ".join(phrases))
    summary = getattr(exc, REPLY_SUMMARY_ATTRIBUTE, "")
    if isinstance(summary, str) and summary:
        parts.append(summary)
    return " | ".join(parts) if parts else "no known code or message found"


def describe(exc: BaseException) -> str:
    """One safe line: class, library stage and hint."""
    return f"{type(exc).__name__} in {failing_stage(exc)}. Server hint: {failure_hint(exc)}"
