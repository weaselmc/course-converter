"""Admin — manage who can sign in (the People tab / allow-list).

Only the configured admin (owner, ADMIN_EMAIL) can use these. Adding a TAFE
address lets it sign in; removing one blocks it. The admin themselves is always
able to sign in, so they can't lock themselves out.

  GET    /api/v1/admin/recipients           -> list who can sign in
  POST   /api/v1/admin/recipients  {email}  -> allow a TAFE address to sign in
  DELETE /api/v1/admin/recipients/{email}   -> block (remove) a TAFE address
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import userstore
from ..auth import AuthContext, is_admin, require_auth
from ..config import settings

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


def require_admin(ctx: AuthContext = Depends(require_auth)) -> AuthContext:
    if not is_admin(ctx.upn):
        raise HTTPException(403, "this action is restricted to the admin")
    return ctx


class RecipientBody(BaseModel):
    email: str = Field(min_length=5, max_length=254)


def _domain_ok(email: str) -> bool:
    dom = (settings.login_allowed_domain or "").strip().lower()
    e = email.strip().lower()
    return (e.endswith("@" + dom)) if dom else True


def _people() -> list[dict]:
    return [{"email": e, "can_sign_in": True} for e in userstore.list_allowed()]


@router.get("/recipients")
def list_recipients(ctx: AuthContext = Depends(require_admin)) -> dict:
    people = _people()
    return {
        "ok": True,
        "recipients": people,
        "count": len(people),
        "domain": settings.login_allowed_domain,
        "admin": settings.admin_email,
    }


@router.post("/recipients")
def add_recipient(body: RecipientBody, ctx: AuthContext = Depends(require_admin)) -> dict:
    email = body.email.strip().lower()
    if not _domain_ok(email):
        raise HTTPException(400, f"only @{(settings.login_allowed_domain)} addresses can sign in")
    userstore.add_allowed(email)
    return {
        "ok": True,
        "recipients": _people(),
        "message": f"{email} can now sign in",
    }


@router.delete("/recipients/{email}")
def remove_recipient(email: str, ctx: AuthContext = Depends(require_admin)) -> dict:
    e = email.strip().lower()
    try:
        userstore.remove_allowed(e)
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    return {
        "ok": True,
        "recipients": _people(),
        "message": f"{e} is now blocked from signing in",
    }
