"""Identity layer — who is calling this app.

Model: Azure App Service Authentication (Entra ID) is the enforcement
boundary. The platform redirects unauthenticated browsers to
login.microsoftonline.com and, for every authenticated request, injects
the user's claims into the ``X-MS-CLIENT-PRINCIPAL`` header
(base64url-encoded JSON).

This module is the in-app layer:
- parse that header into an :class:`AuthContext` (identity for audit trails),
- enforce the pinned tenant (``AUTH_TENANT_ID``) as defense in depth, so a
  token from another tenant can never pass even if platform config drifts,
- expose a FastAPI dependency ``require_auth`` that gates all /api/* routes.

When ``AUTH_REQUIRED=*** (local dev) the dependency is a pass-through and
``settings.dev_user`` is used as the identity for audit trails.
"""
from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass

from fastapi import HTTPException, Request

from . import sessions, userstore
from .config import settings

CLIENT_PRINCIPAL_HEADER = "X-MS-CLIENT-PRINCIPAL"


@dataclass(frozen=True)
class AuthContext:
    """A signed-in user, as attested by the platform."""

    upn: str                 # e.g. Mark.Buttsworth@nmtafe.wa.edu.au
    name: str = ""
    tenant_id: str = ""      # tid (platform path only)
    object_id: str = ""      # oid (platform path only)
    method: str = "local"    # "local" | "platform" | "dev"

    @property
    def display(self) -> str:
        return self.name or self.upn


def _b64url_decode(value: str) -> bytes:
    pad = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + pad)


def parse_client_principal(header_value: str | None) -> AuthContext | None:
    """Parse the X-MS-CLIENT-PRINCIPAL header. Returns None if absent/invalid.

    Tolerates both the classic layout
    ({"id_claims": {"tid": ..., "upn": ...}, ...}) and a flat claims dict.
    """
    if not header_value:
        return None
    try:
        raw = _b64url_decode(header_value.strip())
        data = json.loads(raw.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None

    claims = data.get("id_claims") if isinstance(data.get("id_claims"), dict) else {}
    if not claims:
        claims = data  # flat layout

    upn = str(claims.get("upn") or claims.get("preferred_username") or "").strip()
    if not upn:
        return None
    return AuthContext(
        upn=upn,
        name=str(claims.get("name") or data.get("name") or "").strip(),
        tenant_id=str(claims.get("tid") or data.get("tid") or "").strip(),
        object_id=str(claims.get("oid") or data.get("oid") or "").strip(),
        method="platform",
    )


def _from_session(request: Request) -> AuthContext | None:
    """Resolve identity from the magic-code session cookie."""
    token = request.cookies.get(settings.session_cookie_name)
    got = sessions.validate_token(token)
    if not got:
        return None
    email, name = got
    # Re-check policy in case the domain/allow-list changed since the cookie was minted.
    e = email.lower()
    dom = (settings.login_allowed_domain or "").strip().lower()
    if dom and not e.endswith("@" + dom):
        return None
    if not userstore.is_allowed(email):
        return None
    return AuthContext(upn=email, name=name or email, method="local")


def resolve_identity(request: Request) -> AuthContext | None:
    """Best-effort identity: session cookie first, then platform header."""
    ctx = _from_session(request)
    if ctx is not None:
        return ctx
    ctx = parse_client_principal(request.headers.get(CLIENT_PRINCIPAL_HEADER))
    if ctx is not None:
        if settings.auth_tenant_id and ctx.tenant_id and ctx.tenant_id != settings.auth_tenant_id:
            return None
        return ctx
    return None


async def require_auth(request: Request) -> AuthContext:
    """FastAPI dependency: resolve the caller's identity or reject.

    - AUTH_REQUIRED=*** -> dev identity, no credentials needed.
    - AUTH_REQUIRED=*** -> a valid local-user-database session cookie OR a
      valid platform-injected principal is required.
    """
    if not settings.auth_required:
        return AuthContext(upn=settings.dev_user, name="Local dev", method="dev")

    ctx = resolve_identity(request)
    if ctx is None:
        raise HTTPException(
            401,
            "not signed in — enter your TAFE email and the sign-in code sent to it",
        )
    return ctx


def current_identity(request: Request) -> AuthContext:
    """Same as require_auth but never raises (for read-only /me)."""
    if not settings.auth_required:
        return AuthContext(upn=settings.dev_user, name="Local dev", method="dev")
    return resolve_identity(request) or AuthContext(upn="(not signed in)", method="dev")


def is_admin(user_upn: str) -> bool:
    """True if ``user_upn`` is the configured admin (owner)."""
    admin = (settings.admin_email or "").strip().lower()
    if not admin:
        return False
    return (user_upn or "").strip().lower() == admin
