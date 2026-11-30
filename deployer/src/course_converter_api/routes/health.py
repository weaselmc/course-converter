from fastapi import APIRouter

from .. import __version__
from ..config import settings
from ..jobs import store

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "version": __version__}


@router.get("/readyz")
def readyz() -> dict:
    """Dependency check — 200 only when the import script is present."""
    from pathlib import Path

    script = Path(settings.import_script_path)
    ok = script.is_file()
    return {
        "status": "ready" if ok else "degraded",
        "import_script": str(script) if ok else f"MISSING: {script} (see deployer/vendor/README.md)",
        "dry_run": settings.dry_run,
        "active_jobs": len([j for j in store._jobs.values() if j.status in ("queued", "running")]),
    }
