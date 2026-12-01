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

    # Usage/course tracking (JSONL; app disk — export via /api/v1/audit/export)
    audit_path: str = "audit/usage.jsonl"

    # Local dev safety: when set, the runner logs the command and exits 0
    dry_run: bool = False

    @property
    def import_script_path(self) -> str:
        return self.canvas_import_script


settings = Settings()
