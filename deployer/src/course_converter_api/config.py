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

    # Local dev safety: when set, the runner logs the command and exits 0
    dry_run: bool = False

    @property
    def import_script_path(self) -> str:
        return self.canvas_import_script


settings = Settings()
