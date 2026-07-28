"""Logging helpers that keep sensitive application data out of records."""

from __future__ import annotations

import re
from collections.abc import Mapping

_SENSITIVE_KEYS = {
    "password",
    "apikey",
    "authorization",
    "cookie",
    "cookies",
    "setcookie",
    "refreshtoken",
    "accesstoken",
    "documenttext",
    "studentanswer",
    "studentanswers",
    "answer",
    "answers",
}


def _normalized_key(key: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).casefold())


def redact_sensitive(value: object) -> object:
    """Return a recursively redacted copy without modifying ``value``."""

    if isinstance(value, Mapping):
        return {
            key: (
                "[REDACTED]"
                if _normalized_key(key) in _SENSITIVE_KEYS
                else redact_sensitive(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_sensitive(item) for item in value)
    return value
