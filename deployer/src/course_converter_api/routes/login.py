"""Magic-code (passwordless) login — domain restriction + one-time email code.

Flow:
  POST /api/v1/login/request  {email}
     -> email must end in LOGIN_ALLOWED_DOMAIN (default nmtafe.wa.edu.au)
     -> (optionally) must be in the allow-list if one is configured
     -> generate a 6-digit code, store it (TTL + attempt limit), send it by
        email (MAIL_BACKEND), return "check your email"
  POST /api/v1/login/verify   {email, code}
     -> validate the code (pending, unexpired, attempts left, matches)
     -> create a signed session cookie, return ok
  POST /api/v1/logout         -> clear the session
  GET  /api/v1/session        -> who is signed in

The code is single-use and short-lived. Receiving the email is the proof that
the person controls the mailbox (valid address + access) — the whole point of
the passwordless flow.
"""
from __future__ import annotations

import secrets
import threading
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import mailer, sessions, userstore
from ..config import settings

router = APIRouter(prefix="/api/v1", tags=["login"])

# ── in-memory code store + throttles (single-process; codes are short-lived) ──
_codes: dict[str, dict] = {}
_code_lock = threading.Lock()
_req_attempts: dict[str, list[float]] = {}


def _norm(e: str) -> str:
    return (e or "").strip().lower()


def _domain_ok(email: str) -> bool:
    e = _norm(email)
    dom = (settings.login_allowed_domain or "").strip().lower()
    if not dom:
        return True
    return e.endswith("@" + dom)


def _gen_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


class EmailBody(BaseModel):
    email: str = Field(min_length=5, max_length=254)


class VerifyBody(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    code: str = Field(min_length=4, max_length=8)


def _check_authorized(email: str) -> None:
    if not email or "@" not in email:
        raise HTTPException(400, "enter a valid email address")
    if not _domain_ok(email):
        raise HTTPException(400, f"only @{(settings.login_allowed_domain)} addresses can sign in")
    if userstore.is_blocked(email):
        raise HTTPException(403, "this account has been suspended — contact your course team")


@router.post("/login/request")
def login_request(body: EmailBody, request: Request) -> dict:
    email = _norm(body.email)
    _check_authorized(email)

    # throttle code requests per email+ip
    ip = request.client.host if request.client else ""
    key = f"{email}|{ip}"
    now = time.time()
    win = settings.login_request_window_seconds
    maxn = settings.login_request_max_per_window
    live = [t for t in _req_attempts.get(key, []) if now - t < win]
    if len(live) >= maxn:
        raise HTTPException(429, "too many code requests — wait a few minutes and try again")
    live.append(now)
    _req_attempts[key] = live

    code = _gen_code()
    with _code_lock:
        _codes[email] = {
            "code": code,
            "exp": int(time.time()) + settings.login_code_ttl_seconds,
            "attempts": 0,
        }
    try:
        mailer.send_verification_email(email, code)
    except Exception:  # noqa: BLE001 — delivery failed
        with _code_lock:
            _codes.pop(email, None)
        raise HTTPException(502, "could not send the verification email — try again in a moment")

    return {"ok": True, "sent": True, "email": email, "message": "check your email for the sign-in code"}


@router.post("/login/verify")
def login_verify(body: VerifyBody, request: Request, response: Response) -> dict:
    email = _norm(body.email)
    _check_authorized(email)
    entered = body.code.strip()

    with _code_lock:
        rec = _codes.get(email)
        if rec is None:
            raise HTTPException(401, "no code pending — request a new one")
        if rec["attempts"] >= settings.login_code_max_attempts:
            _codes.pop(email, None)
            raise HTTPException(401, "too many attempts — request a new code")
        if int(time.time()) > rec["exp"]:
            _codes.pop(email, None)
            raise HTTPException(401, "code expired — request a new one")
        if not secrets.compare_digest(rec["code"], entered):
            rec["attempts"] += 1
            raise HTTPException(401, "incorrect code")
        del _codes[email]  # single-use

    # Proving they control the mailbox is the authorization — auto-register
    # the account now so it's saved + they can sign in again (no pre-auth).
    userstore.register(email)

    token = sessions.create_token(email, "")
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_max_age_seconds,
        httponly=True,
        samesite="lax",
        path="/",
        secure=(request.url.scheme == "https"),
    )
    return {"ok": True, "email": email, "message": "signed in"}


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
    return {"signed_in": True, "email": email, "name": name}
