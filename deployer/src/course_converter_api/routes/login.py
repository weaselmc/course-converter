"""Login / logout — local user database (email + passphrase).

- ``POST /api/v1/login``   {email, passphrase} -> validate, set session cookie
- ``POST /api/v1/logout``  -> clear the session cookie
- ``GET  /api/v1/session`` -> who is signed in (for the UI to toggle views)

Login is rate-limited (per email+IP) to blunt passphrase brute-forcing.
Errors are deliberately generic ("invalid email or passphrase") so the
endpoint does not reveal which emails are on the allow-list.
"""
from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import sessions, userstore
from ..config import settings

router = APIRouter(prefix="/api/v1", tags=["login"])

# ── simple in-memory login throttle ──────────────────────────
_attempts: dict[str, list[float]] = {}
_MAX_ATTEMPTS = 5
_WINDOW_S = 300  # 5 minutes


def _throttle_ok(key: str) -> bool:
    now = time.time()
    live = [t for t in _attempts.get(key, []) if now - t < _WINDOW_S]
    if len(live) >= _MAX_ATTEMPTS:
        _attempts[key] = live
        return False
    live.append(now)
    _attempts[key] = live
    return True


class LoginBody(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    passphrase: str = Field(min_length=4, max_length=256)


def _set_cookie(response: Response, token: str, secure: bool) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_max_age_seconds,
        httponly=True,
        samesite="lax",
        path="/",
        secure=secure,
    )


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response) -> dict:
    email = body.email.strip()
    key = f"{email.lower()}|{(request.client.host if request.client else '')}"
    if not _throttle_ok(key):
        raise HTTPException(429, "too many sign-in attempts — wait a few minutes and try again")
    u = userstore.verify(email, body.passphrase)
    if u is None:
        # Same message whether the email is unknown or the passphrase is wrong.
        raise HTTPException(401, "invalid email or passphrase")
    token = sessions.create_token(u.get("email", email), u.get("name", ""))
    _set_cookie(response, token, secure=(request.url.scheme == "https"))
    return {"ok": True, "email": u.get("email", email), "name": u.get("name", "")}


@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
    response.delete_cookie(settings.session_cookie_name, path="/")
    return {"ok": True}


@router.get("/session")
def session_info(request: Request) -> dict:
    got = sessions.validate_token(request.cookies.get(settings.session_cookie_name))
    if not got:
        return {"signed_in": False}
    email, name = got
    u = userstore.find(email)
    active = bool(u and u.get("active", True))
    return {"signed_in": active, "email": email, "name": name, "active": active}
