"""Sign-in allow-list — the access gate the admin manages via the People tab.

The admin (ADMIN_EMAIL) can always sign in (they manage the list). Everyone
else can sign in only while they're in the allow-list. Add a person in the
People tab -> they can sign in. Remove them -> they're blocked.

Stored in a JSON file at USERS_FILE (default ``data/users.json`` on the app
disk); survives restarts. Accepted shapes (JSON array):
    ["someone@nmtafe.wa.edu.au", ...]
    [{"email": "someone@nmtafe.wa.edu.au", "active": true}, ...]
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any

from .config import settings


_lock = threading.Lock()


def _path() -> str:
    return (settings.users_file or "").strip() or "data/users.json"


def _admin() -> str:
    return (settings.admin_email or "").strip().lower()


def _read() -> list[str]:
    """Read the allow-list (empty if the source is missing/invalid)."""
    raw = (settings.users_json or "").strip()
    p = _path()
    source: Any = None
    if raw:
        try:
            source = json.loads(raw)
        except json.JSONDecodeError:
            source = []
    elif p and os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                source = json.load(f)
        except (json.JSONDecodeError, OSError):
            source = []
    out: list[str] = []
    for item in source if isinstance(source, list) else []:
        if isinstance(item, str):
            e = item.strip().lower()
            if e:
                out.append(e)
        elif isinstance(item, dict):
            e = (item.get("email") or "").strip().lower()
            if e and item.get("active", True):
                out.append(e)
    seen: set[str] = set()
    res: list[str] = []
    for e in out:
        if e not in seen:
            seen.add(e)
            res.append(e)
    return res


def _write(emails: list[str]) -> None:
    p = _path()
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sorted(set(emails)), f, indent=2)
    os.replace(tmp, p)


def is_allowed(email: str) -> bool:
    """Gate: the admin always passes; everyone else must be in the allow-list."""
    e = (email or "").strip().lower()
    if not e:
        return False
    a = _admin()
    if a and e == a:
        return True
    return e in _read()


def list_allowed() -> list[str]:
    a = _admin()
    lst = _read()
    if a and a not in lst:
        lst = [a] + lst
    return sorted(set(lst))


def add_allowed(email: str) -> list[str]:
    e = (email or "").strip().lower()
    with _lock:
        lst = _read()
        if e and e not in lst:
            lst.append(e)
        _write(lst)
    return list_allowed()


def remove_allowed(email: str) -> list[str]:
    e = (email or "").strip().lower()
    a = _admin()
    if a and e == a:
        raise ValueError("you can't remove the admin — you're always able to sign in")
    with _lock:
        lst = [x for x in _read() if x != e]
        _write(lst)
    return list_allowed()


def configured() -> bool:
    """The allow-list is always the gate now (the admin bypass is separate)."""
    return True
