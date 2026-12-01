"""Admin — manage who can sign in (Mailgun authorized recipients).

Only the configured admin (owner, ADMIN_EMAIL) can use these. They let the owner
add a TAFE address (which triggers Mailgun to send that person an activation
email), see who's been added / activated, and remove someone to free a slot.

  GET    /api/v1/admin/recipients           -> list (email + activated + limit)
  POST   /api/v1/admin/recipients  {email}  -> add + send activation email
  DELETE /api/v1/admin/recipients/{email}   -> remove
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import recipients as mg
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


@router.get("/recipients")
def list_recipients(ctx: AuthContext = Depends(require_admin)) -> dict:
    return mg.list_recipients()


@router.post("/recipients")
def add_recipient(body: RecipientBody, ctx: AuthContext = Depends(require_admin)) -> dict:
    email = body.email.strip().lower()
    if not _domain_ok(email):
        raise HTTPException(400, f"only @{(settings.login_allowed_domain)} addresses can be added")
    r = mg.add_recipient(email)
    if not r["ok"]:
        raise HTTPException(400, "Mailgun rejected that address: " + (r.get("raw") or "unknown error")[:180])
    return {
        "ok": True,
        "recipient": r.get("recipient"),
        "message": f"activation email sent to {email} — they must click the link in it to activate",
    }


@router.delete("/recipients/{email}")
def remove_recipient(email: str, ctx: AuthContext = Depends(require_admin)) -> dict:
    r = mg.remove_recipient(email.strip().lower())
    if not r["ok"]:
        raise HTTPException(400, "Mailgun could not remove that address: " + (r.get("raw") or "unknown error")[:180])
    return {"ok": True, "message": r.get("message") or f"removed {email}"}
