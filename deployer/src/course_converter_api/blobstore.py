"""Durable Blob Storage backup for job archives.

Writes each run's archive.zip (and, on request, the full job tree) to a Blob
container so the analysis material survives the app's ephemeral local disk.

Config (env / app settings):
  STORAGE_CONNECTION_STRING   Azure storage connection string (secret, app setting)
  JOBS_BLOB_CONTAINER         container name (default: "cc-jobs")

The upload is best-effort: any failure is logged, never raised, so it can't
break the job or the API.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("cc.blob")

CONTAINER_ENV = "JOBS_BLOB_CONTAINER"
DEFAULT_CONTAINER = "cc-jobs"


def _container() -> str:
    return os.environ.get(CONTAINER_ENV, "").strip() or DEFAULT_CONTAINER


def _conn() -> str:
    return os.environ.get("STORAGE_CONNECTION_STRING", "").strip()


def upload_bytes(container: str, blob_name: str, data: bytes,
                 content_type: str = "application/zip") -> bool:
    """Upload raw bytes to <container>/<blob_name>. Returns True on success."""
    conn = _conn()
    if not conn:
        log.warning("STORAGE_CONNECTION_STRING not set — skipping blob backup")
        return False
    try:
        from azure.storage.blob import BlobServiceClient
        svc = BlobServiceClient.from_connection_string(conn)
        svc.create_container(container)          # no-op if it already exists
        blob = svc.get_blob_client(container, blob_name)
        blob.upload_blob(data, overwrite=True, content_type=content_type)
        log.info("blob backup ok: %s/%s (%d bytes)", container, blob_name, len(data))
        return True
    except Exception as e:
        log.warning("blob backup failed (%s): %s", container, e, exc_info=True)
        return False


def upload_job_archive(job_id: str, job_dir: Path, container: str | None = None) -> bool:
    """Upload the job's durable artifacts to Blob storage.

    Uploads BOTH:
      <container>/<job_id>/package.zip   the generated course package (what the
                                         user downloads / imports to Canvas)
      <container>/<job_id>/archive.zip   the analysis archive (inputs, output,
                                         LLM logs, meta)

    Returns True if the package uploaded (the archive is best-effort on top).
    """
    container = container or _container()
    job_dir = Path(job_dir)
    ok = False
    # 1. The course package (the primary generated artifact).
    pkg = job_dir / "package.zip"
    if pkg.exists():
        ok = upload_bytes(container, f"{job_id}/package.zip", pkg.read_bytes(), "application/zip")
    else:
        log.warning("no package.zip for %s — nothing durable to back up", job_id)
    # 2. The analysis archive (inputs + output MD + LLM logs + meta).
    archive = job_dir / "archive.zip"
    if archive.exists():
        upload_bytes(container, f"{job_id}/archive.zip", archive.read_bytes(), "application/zip")
    return ok


def download_blob(container: str, blob_name: str) -> bytes | None:
    """Download a blob to bytes. Returns None if the connection string is unset
    or the blob does not exist."""
    conn = _conn()
    if not conn:
        return None
    try:
        from azure.storage.blob import BlobServiceClient
        svc = BlobServiceClient.from_connection_string(conn)
        blob = svc.get_blob_client(container, blob_name)
        return blob.download_blob().readall()
    except Exception as e:
        log.info("blob download failed (%s/%s): %s", container, blob_name, e)
        return None


def download_job_package(job_id: str, container: str | None = None) -> bytes | None:
    """Fetch the durable course package for a job from Blob storage. None if
    the blob is absent (or storage is not configured)."""
    container = container or _container()
    return download_blob(container, f"{job_id}/package.zip")


def list_durable_jobs(container: str | None = None) -> list[dict]:
    """List jobs that have a durable package.zip in Blob storage. Returns
    [{id, created, ...}] (blob name is '<job_id>/package.zip'). Used to extend
    the on-disk history with jobs whose local disk was wiped."""
    conn = _conn()
    if not conn:
        return []
    out: list[dict] = []
    try:
        from azure.storage.blob import BlobServiceClient
        svc = BlobServiceClient.from_connection_string(conn)
        container = container or _container()
        for b in svc.list_blobs(container, name_starts_with="", include=["snapshots"]):
            name = b["name"]
            if not name.endswith("/package.zip"):
                continue
            job_id = name[: -len("/package.zip")]
            props = b.get("properties", {}) if isinstance(b, dict) else {}
            out.append({
                "id": job_id,
                "job_id": job_id,
                "source": "blob",
                "package_available": True,
                "created": (props.get("last_modified") or b.get("last_modified") or "").isoformat()
                           if hasattr(props.get("last_modified") or b.get("last_modified"), "isoformat")
                           else (str(props.get("last_modified") or b.get("last_modified") or "")),
            })
    except Exception as e:
        log.info("blob job listing failed: %s", e)
        return []
    out.sort(key=lambda m: m.get("created") or "", reverse=True)
    return out
