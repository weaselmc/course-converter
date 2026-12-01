"""Signed session cookies — stateless, HMAC-SHA256.

A session token is ``base64url(payload).base64url(hmac)`` where payload is
JSON ``{email, name, exp, jti}`` and the HMAC is computed over the base64
payload with the session secret. Validation recomputes the HMAC (constant
time) and checks expiry. No server-side session store, so it survives a
single-process restart only if the secret is shared (SESSION_SECRET).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Optional

from .config import settings

_secret_b: bytes | None = None


def _secret() -> bytes:
    global _secret_b
    if _secret_b is None:
        s = (settings.session_secret or "").strip()
        if s:
            _secret_b = s.encode("utf-8")
        else:
            _secret_b = secrets.token_bytes(32)
    return _secret_b


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def create_token(email: str, name: str = "") -> str:
    payload = {
        "email": (email or "").strip(),
        "name": (name or "").strip(),
        "exp": int(time.time()) + settings.session_max_age_seconds,
        "jti": secrets.token_hex(8),
    }
    body = _b64e(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    sig = _b64e(hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def validate_token(token: str | None) -> tuple[str, str] | None:
    """Return (email, name) if the token is valid and unexpired, else None."""
    if not token or "." not in token:
        return None
    body, _, sig = token.partition(".")
    if not body or not sig:
        return None
    expected = _b64e(hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(_b64d(body).decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(payload, dict):
        return None
    try:
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
    except (TypeError, ValueError):
        return None
    email = (payload.get("email") or "").strip()
    if not email:
        return None
    return email, (payload.get("name") or "").strip()
