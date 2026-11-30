"""Process endpoints — the automated Processor behind the same service.

POST /api/v1/process
  multipart form: materials (ZIP of pdf/docx/pptx), course_hint?
  -> 202 {"job_id": ...}   (runs the processor pipeline: DI + GPT-4o
                            -> MD package ZIP; download below)

GET  /api/v1/process/{job_id}             -> status
GET  /api/v1/process/{job_id}/package     -> the resulting course ZIP

The Processor needs Azure OpenAI (+ Document Intelligence for PDFs).
If those aren't configured the job fails fast with a clear message —
the Deployer endpoints above work without them.
"""
from __future__ import annotations

import threading

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from ..config import settings
from ..jobs import Job, store
from ..security import new_job_id

router = APIRouter(prefix="/api/v1/process", tags=["process"])


@router.post("", status_code=202)
async def process(
    materials: UploadFile = File(..., description="ZIP of pdf/docx/pptx course materials"),
    course_hint: str | None = Form(None, description="course title/shape hint for the planner"),
) -> dict:
    data = await materials.read()
    if not data:
        raise HTTPException(422, "materials upload is empty")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"upload exceeds {settings.max_upload_mb} MB")

    job = Job(
        id=new_job_id(),
        kind="process",
        status="queued",
        detail={"materials_bytes": len(data), "course_hint": course_hint or ""},
    )
    store.add(job)
    job.status = "running"
    threading.Thread(target=_run_process, args=(job, data, course_hint or ""), daemon=True).start()
    return {"job_id": job.id, "status": job.status}


def _run_process(job: Job, data: bytes, hint: str) -> None:
    import os
    import tempfile
    from pathlib import Path

    try:
        from processor.cli import run_pipeline

        tmp = Path(tempfile.mkdtemp(prefix="cc-materials-"))
        src = tmp / "materials.zip"
        src.write_bytes(data)
        out = Path("jobs") / job.id / "package.zip"
        out.parent.mkdir(parents=True, exist_ok=True)

        report = run_pipeline(str(src), str(out), course_hint=hint)
        job.detail["course"] = report.course
        job.detail["files"] = report.files
        job.detail["issues"] = [i.to_dict() for i in report.issues if i.severity == "error"]
        job._package_bytes = out.read_bytes()  # type: ignore[attr-defined]
        job.package_name = "course-package.zip"
        job.status = "succeeded"
    except Exception as exc:  # noqa: BLE001
        job.log(f"ERROR: {type(exc).__name__}: {exc}")
        job.status = "failed"
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(Path("jobs") / job.id / "work", ignore_errors=True)


@router.get("/{job_id}")
def get_process(job_id: str) -> dict:
    job = store.get(job_id)
    if job is None or job.kind != "process":
        raise HTTPException(404, "job not found (or expired)")
    return job.snapshot(include_logs=True)


@router.get("/{job_id}/package")
def download_package(job_id: str) -> Response:
    job = store.get(job_id)
    if job is None or job.kind != "process":
        raise HTTPException(404, "job not found (or expired)")
    if job.status != "succeeded" or job._package_bytes is None:  # type: ignore[attr-defined]
        raise HTTPException(409, f"package not ready (status={job.status})")
    return Response(
        content=job._package_bytes,  # type: ignore[attr-defined]
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{job.package_name}"'},
    )
