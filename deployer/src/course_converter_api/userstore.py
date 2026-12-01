"""Optional approved-email allow-list (a second gate on top of the domain check).

The primary login gate is the domain restriction + a magic code proving mailbox
control. This module adds an OPTIONAL allow-list: if a user list is configured
(USERS_JSON app setting, or USERS_FILE in dev), only those emails may sign in.
If no list is configured, ANY address in the allowed domain may sign in (they
still must pass the magic-code step).

Accepted shapes (JSON array):
    ["someone@nmtafe.wa.edu.au", "other@nmtafe.wa.edu.au"]
    [{"email": "someone@nmtafe.wa.edu.au", "name": "...", "active": true}, ...]
"""
from __future__ import annotations

import json
import os
from typing import Any

from .config import settings


def _load_raw() -> list[Any] | None:
    """Return the raw list from config, or None if no allow-list is set."""
    raw = (settings.users_json or "").strip()
    if raw:
        try:
            data = json.loads(raw)
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []
    path = (settings.users_file or "").strip()
    if path and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []
    return None  # no allow-list configured


def configured() -> bool:
    """True if an allow-list is present (even if empty)."""
    return _load_raw() is not None


def _emails() -> set[str]:
    data = _load_raw()
    if data is None:
        return set()
    out: set[str] = set()
    for item in data:
        if isinstance(item, str):
            e = item.strip().lower()
            if e:
                out.add(e)
        elif isinstance(item, dict):
            e = (item.get("email") or "").strip().lower()
            active = item.get("active", True)
            if e and active:
                out.add(e)
    return out


def is_allowed(email: str) -> bool:
    """Gate: no allow-list -> allow; allow-list set -> email must be in it."""
    e = (email or "").strip().lower()
    if not e:
        return False
    if not configured():
        return True
    return e in _emails()


def list_allowed() -> list[str]:
    return sorted(_emails())
