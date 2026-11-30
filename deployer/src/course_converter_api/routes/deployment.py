"""Deploy endpoints — wrap canvas_import.py with a job model.

POST /api/v1/deploy
  multipart form: package (ZIP: session*.md + media/ + context.json)
  form fields:    course_id, canvas_url?, media_folder?
  header:         X-Canvas-Token (the ONLY place the token is accepted)
  -> 202 {"job_id": ...}

GET  /api/v1/deploy/{job_id}?logs=200
  -> status, exit code, detail, redacted log tail

DELETE /api/v1/deploy/{job_id}   -> cancel a running import
"""
from __future__ import annotations

from fastapi import APIRouter, File, Form, Header, HTTPException, Query, UploadFile

from ..config import settings
from ..jobs import Job, store
from ..runner import run_import
from ..security import new_job_id, token_from_header

router = APIRouter(prefix="/api/v1/deploy", tags=["deploy"])


@router.post("", status_code=202)
async def deploy(
    package: UploadFile = File(..., description="course package ZIP (MD + media/ + context.json)"),
    course_id: int = Form(None, description="Canvas course ID"),  # type: ignore[assignment]
    canvas_url: str | None = Form(None),
    media_folder: str | None = Form(None, description='course files folder for media (default "Course Images")'),
    x_canvas_token: str | None = Header(None, alias="X-Canvas-Token"),
) -> dict:
    token = _token(x_canvas_token)
    course_id = course_id if course_id is not None else settings.canvas_default_course_id
    if course_id is None:
        raise HTTPException(422, "course_id is required (form field or server default)")

    data = await package.read()
    if not data:
        raise HTTPException(422, "package upload is empty")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"package exceeds {settings.max_upload_mb} MB")

    job = Job(
        id=new_job_id(),
        kind="deploy",
        status="queued",
        token=token,
        detail={
            "course_id": course_id,
            "canvas_url": canvas_url or settings.canvas_default_url,
            "media_folder": media_folder or settings.canvas_default_media_folder,
            "package_bytes": len(data),
        },
    )
    store.add(job)

    import threading

    job.status = "running"
    threading.Thread(
        target=run_import,
        args=(job, data, course_id, canvas_url or settings.canvas_default_url,
              media_folder or settings.canvas_default_media_folder),
        daemon=True,
    ).start()
    return {"job_id": job.id, "status": job.status}


@router.get("/{job_id}")
def get_deploy(job_id: str, logs: int = Query(200, ge=0, le=2000)) -> dict:
    job = store.get(job_id)
    if job is None or job.kind != "deploy":
        raise HTTPException(404, "job not found (or expired)")
    return job.snapshot(include_logs=logs > 0, log_tail=logs)


@router.delete("/{job_id}")
def cancel_deploy(job_id: str) -> dict:
    if store.request_cancel(job_id):
        job = store.get(job_id)
        if job:
            job.status = "cancelling"
        return {"job_id": job_id, "status": "cancelling"}
    raise HTTPException(409, "job is not running")


def _token(header_value: str | None) -> str:
    try:
        return token_from_header(header_value)
    except ValueError as exc:
        raise HTTPException(401, str(exc)) from exc
