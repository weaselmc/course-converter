"""Local user database — approved users + passphrase verification.

This is the auth path for when you do NOT have a Microsoft Entra app
registration (so no platform SSO). It is an explicit allow-list: only the
email addresses listed here can sign in, each with their own passphrase.

Security model
--------------
- Passphrases are NEVER stored in plain text. Each user has a random salt and
  a PBKDF2-HMAC-SHA256 digest (600k iterations — OWASP minimum). An attacker
  who obtains the user list gets salted hashes, not passwords.
- Lookup and comparison are constant-time (hmac.compare_digest) to avoid
  trivial timing leaks.
- The list itself is small (dozens of TAFE staff) and lives in app settings
  (USERS_JSON) on Azure or a local file (USERS_FILE) in dev — chosen so it
  survives redeploys without extra infrastructure.
- This is a barrier + per-person attribution, not cryptographic identity
  verification. It is only as strong as keeping the passphrases secret.

The list shape (JSON array) is:
    [
      {"email": "someone@nmtafe.wa.edu.au", "name": "Someone",
       "salt": "<b64>", "hash": "<b64>", "active": true},
      ...
    ]
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from typing import Any

from .config import settings

PBKDF2_ITERATIONS = 600_000
_ALG = "sha256"


# ────────────────────────── load ──────────────────────────

def _load() -> list[dict]:
    """Return the user list from USERS_JSON, then USERS_FILE, else []."""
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
    return []


# ────────────────────────── hashing ──────────────────────────

def make_salt() -> str:
    """Random 128-bit salt, base64-encoded."""
    return base64.b64encode(os.urandom(16)).decode("ascii")


def hash_passphrase(passphrase: str, salt_b64: str) -> str:
    """PBKDF2-HMAC-SHA256(passphrase, salt, 600k) -> base64 digest."""
    salt = base64.b64decode(salt_b64)
    dk = hashlib.pbkdf2_hmac(_ALG, passphrase.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return base64.b64encode(dk).decode("ascii")


def make_credentials(passphrase: str) -> tuple[str, str]:
    """Return (salt_b64, hash_b64) for a new passphrase."""
    salt = make_salt()
    return salt, hash_passphrase(passphrase, salt)


# ────────────────────────── lookups ──────────────────────────

def _norm(email: str) -> str:
    return (email or "").strip().lower()


def find(email: str) -> dict[str, Any] | None:
    """Return the raw user record for an email (case-insensitive), or None."""
    e = _norm(email)
    for u in _load():
        if isinstance(u, dict) and _norm(u.get("email")) == e:
            return u
    return None


def verify(email: str, passphrase: str) -> dict[str, Any] | None:
    """Return the user record if email+passphrase are valid and active."""
    u = find(email)
    if u is None or not u.get("active", True):
        return None
    salt = u.get("salt") or ""
    expected = u.get("hash") or ""
    if not salt or not expected:
        return None
    try:
        actual = hash_passphrase(passphrase, salt)
    except Exception:  # noqa: BLE001 — malformed salt; reject
        return None
    if hmac.compare_digest(expected, actual):
        return u
    return None


def list_users() -> list[dict[str, Any]]:
    """Non-secret projection of the user list (for admin listing)."""
    out = []
    for u in _load():
        if not isinstance(u, dict):
            continue
        out.append(
            {
                "email": (u.get("email") or "").strip(),
                "name": (u.get("name") or "").strip(),
                "active": bool(u.get("active", True)),
            }
        )
    return out


def active_count() -> int:
    return sum(1 for u in _load() if isinstance(u, dict) and u.get("active", True))
