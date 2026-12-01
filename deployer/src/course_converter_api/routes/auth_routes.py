"""Identity endpoints.

GET /api/v1/me  -> who is signed in (from the platform-injected header,
                   or the dev identity when AUTH_REQUIRED=***
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..auth import AuthContext, current_identity, require_auth

router = APIRouter(prefix="/api/v1", tags=["auth"])


@router.get("/me")
def me(request: Request) -> dict:
    ctx = current_identity(request)
    from ..config import settings

    return {
        "signed_in": settings.auth_required or bool(ctx.upn),
        "upn": ctx.upn,
        "name": ctx.name,
        "tenant_id": ctx.tenant_id or settings.auth_tenant_id,
        "auth_required": settings.auth_required,
    }
