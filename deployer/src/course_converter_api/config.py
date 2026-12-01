"""Settings — environment-only (Key Vault references on App Service)."""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Where your import script lives (bundled under deployer/vendor/)
    canvas_import_script: str = "vendor/canvas_import.py"
    # Optional defaults surfaced to the UI; per-request values win
    canvas_default_url: str = "https://learn.tafe.wa.edu.au"
    canvas_default_course_id: int | None = None
    canvas_default_media_folder: str = "Course Images"

    # Limits
    max_upload_mb: int = 200
    job_ttl_seconds: int = 3600
    log_ring_size: int = 2000
    import_timeout_seconds: int = 1800

    # Authentication (Azure App Service Authentication / Entra ID).
    # The platform enforces sign-in and injects X-MS-CLIENT-PRINCIPAL;
    # this is the in-app enforcement layer (defense in depth + identity).
    # AUTH_REQUIRED=*** locally so the UI can be exercised without Azure.
    auth_required: bool = True
    # Pinned tenant (TAFE). Empty = accept any signed-in tenant (dev only).
    auth_tenant_id: str = ""
    # When auth is not required, this identity is used for audit trails.
    dev_user: str = "dev-user"

    # Optional approved-email allow-list (a SECOND gate on top of the domain
    # restriction + magic code). By default ANY @nmtafe.wa.edu.au address may
    # sign in (they still must receive the code); set one of these to restrict
    # to specific people.
    #   USERS_JSON  -> inline JSON array of emails (app setting; survives redeploys)
    #   USERS_FILE  -> path to a JSON array file (default: the app-disk allow-list)
    # Shape: ["a@nmtafe.wa.edu.au", ...] or [{"email","name","active"}, ...]
    users_json: str = ""
    users_file: str = "data/users.json"
    # Signed session cookie (stateless HMAC). SESSION_SECRET shares the key
    # across workers; if empty it is generated at startup (sessions drop on
    # restart, which is acceptable for this internal tool).
    session_secret: str = ""
    session_cookie_name: str = "cc_session"
    session_max_age_seconds: int = 43200  # 12 hours

    # ── Magic-code (passwordless) login ──────────────────────────
    # Only emails ending in this domain may sign in (the TAFE tenant).
    login_allowed_domain: str = "nmtafe.wa.edu.au"
    # One-time code lifetime + max verify attempts before a new code is needed.
    login_code_ttl_seconds: int = 600      # 10 minutes
    login_code_max_attempts: int = 5
    login_request_max_per_window: int = 5  # request throttling
    login_request_window_seconds: int = 600
    # The owner/admin who can manage sign-in access (People tab). Empty = no admin.
    admin_email: str = ""

    # Email delivery for the verification code (MAIL_BACKEND).
    #   log      -> write the code to the app log (dev/test; NO real email)
    #   smtp     -> SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASS / SMTP_FROM
    #   sendgrid -> SENDGRID_KEY / SENDGRID_FROM
    #   mailgun  -> MAILGUN_KEY / MAILGUN_DOMAIN / MAILGUN_FROM
    mail_backend: str = "log"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True
    sendgrid_key: str = ""
    sendgrid_from: str = ""
    mailgun_key: str = ""
    mailgun_domain: str = ""
    mailgun_from: str = ""
    # Public base URL (used in the email, e.g. where to enter the code).
    app_public_url: str = "https://course-converter-dev.azurewebsites.net"

    # Usage/course tracking (JSONL; app disk — export via /api/v1/audit/export)
    audit_path: str = "audit/usage.jsonl"

    # Local dev safety: when set, the runner logs the command and exits 0
    dry_run: bool = False

    @property
    def import_script_path(self) -> str:
        return self.canvas_import_script


settings = Settings()
