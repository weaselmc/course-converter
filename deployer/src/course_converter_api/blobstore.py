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
    """Upload the job's archive.zip to Blob storage (durable copy).

    If archive.zip doesn't exist yet, returns False (caller builds it first).
    """
    container = container or _container()
    archive = Path(job_dir) / "archive.zip"
    if not archive.exists():
        log.warning("no archive.zip for %s — nothing to back up", job_id)
        return False
    data = archive.read_bytes()
    return upload_bytes(container, f"{job_id}/archive.zip", data, "application/zip")
