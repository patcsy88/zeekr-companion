"""Where a Zeekr library call failed, described without any text the server sent.

Shared by the login check and the live adapter. Nothing here makes a network call. The output is
an exception class name, a library function and line, and digits that follow a key named like
`code`, plus phrases from our own fixed list. No message text is ever copied.
"""

from __future__ import annotations

import re
import traceback

LIBRARY_PACKAGE = "zeekr_ev_api"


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
    return " | ".join(parts) if parts else "no known code or message found"


def describe(exc: BaseException) -> str:
    """One safe line: class, library stage and hint."""
    return f"{type(exc).__name__} in {failing_stage(exc)}. Server hint: {failure_hint(exc)}"
