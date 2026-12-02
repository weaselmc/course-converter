"""Process endpoints — the automated Processor behind the same service.

POST /api/v1/process
  multipart form: materials (ONE OR MORE pdf/docx/pptx files, or a ZIP of
                  them — no manual zipping required; the service handles it
                  internally), course_hint?
  -> 202 {"job_id": ...}   (runs the processor pipeline: DI + GPT-4o
                           -> MD package ZIP; download below)

GET  /api/v1/process/{job_id}             -> status
GET  /api/v1/process/{job_id}/package     -> the resulting course ZIP

Notes:
- .md files are NOT accepted here (they are previous OUTPUT, not source
  material) — use the /api/v1/refine endpoints to adjust them.
- The Processor needs Azure OpenAI (+ Document Intelligence for PDFs).
  If those aren't configured the job fails fast with a clear message.
"""
from __future__ import annotations

import threading
from dataclasses import asdict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from .. import audit
from ..auth import AuthContext, require_auth
from ..config import settings
from ..jobs import Job, store
from ..security import assert_within, new_job_id, sanitize_filename

router = APIRouter(prefix="/api/v1/process", tags=["process"])

ALLOWED_EXT = (".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".zip",
               ".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp")


@router.post("", status_code=202, dependencies=[Depends(require_auth)])
async def process(
    materials: list[UploadFile] = File(..., description="pdf/docx/pptx files or a ZIP of them (multiple allowed)"),
    course_context: str | None = Form(None, description="course context: notes, scheduling, lab times, and/or URLs"),
    course_hint: str | None = Form(None, description="legacy: course title/shape hint (use course_context instead)"),
    course_urls: str | None = Form(None, description="legacy: further-reading URLs (use course_context instead)"),
    identity: AuthContext = Depends(require_auth),
) -> dict:
    if not materials:
        raise HTTPException(422, "at least one materials file is required")

    total = 0
    files: list[tuple[str, bytes]] = []
    for mf in materials:
        data = await mf.read()
        if not data:
            raise HTTPException(422, f"file '{mf.filename}' is empty")
        name = sanitize_filename(mf.filename or "materials")
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext == "md":
            raise HTTPException(
                422,
                f"'{name}' is a Markdown OUTPUT file — to adjust an existing "
                "generated page, use the 'Adjust existing' panel (/api/v1/refine). "
                f"Source material here must be pdf/doc/docx/ppt/pptx/xls/xlsx (or a ZIP of them).",
            )
        if f".{ext}" not in ALLOWED_EXT:
            raise HTTPException(422, f"unsupported file type '.{ext}' ({name}) — use pdf/doc/docx/ppt/pptx/xls/xlsx/jpg/png/bmp or zip")
        total += len(data)
        files.append((name, data))

    if total > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"total upload exceeds {settings.max_upload_mb} MB")

    job = Job(
        id=new_job_id(),
        kind="process",
        status="queued",
        detail={
            "materials_bytes": total,
            "files": [n for n, _ in files],
            "course_hint": course_hint or "",
            "user": identity.upn,
        },
    )
    # Merge legacy fields into course_context if the new field is empty
    if not course_context:
        parts = []
        if course_hint:
            parts.append(course_hint)
        if course_urls:
            parts.append(course_urls)
        course_context = "\n".join(parts) if parts else None

    store.add(job)
    job.status = "running"
    threading.Thread(
        target=_run_process,
        args=(job, files, course_context or "", identity.upn),
        daemon=True,
    ).start()
    return {"job_id": job.id, "status": job.status}


def _run_process(job: Job, files: list[tuple[str, bytes]], context: str, user: str) -> None:
    import shutil
    import tempfile
    import zipfile
    from pathlib import Path

    t0 = audit.now_ms()
    tmp = Path(tempfile.mkdtemp(prefix="cc-materials-"))
    try:
        from processor.cli import run_pipeline

        used: set[str] = set()
        for name, data in files:
            base, dot, ext = name.rpartition(".")
            candidate, i = name, 1
            while candidate.lower() in used:
                candidate = f"{base}-{i}.{ext}" if dot else f"{name}-{i}"
                i += 1
            (tmp / candidate).write_bytes(data)
            used.add(candidate.lower())
            # a ZIP upload is unpacked into the same dir so the pipeline's
            # directory branch sees its pdf/docx/pptx members
            if candidate.lower().endswith(".zip"):
                try:
                    with zipfile.ZipFile(tmp / candidate) as z:
                        for m in [n for n in z.namelist() if not n.endswith("/")]:
                            target = tmp / sanitize_filename(Path(m).name)
                            assert_within(tmp, target)
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with z.open(m) as src, target.open("wb") as dst:
                                dst.write(src.read())
                    (tmp / candidate).unlink()
                except zipfile.BadZipFile:
                    (tmp / candidate).unlink()
                    raise ValueError(f"'{name}' is not a valid ZIP archive")

        out = Path("jobs") / job.id / "package.zip"
        out.parent.mkdir(parents=True, exist_ok=True)

        report = run_pipeline(str(tmp), str(out), course_context=context)
        job.detail["course"] = report.course
        job.detail["files"] = report.files
        job.detail["issues"] = [asdict(i) for i in report.issues if i.severity == "error"]
        job._package_bytes = out.read_bytes()  # type: ignore[attr-defined]
        job.package_name = "course-package.zip"
        job.status = "succeeded"
    except BaseException as exc:  # noqa: BLE001 — incl. SystemExit: never strand a job
        import traceback
        job.log(f"ERROR: {type(exc).__name__}: {exc}")
        for line in traceback.format_exc().splitlines():
            job.log(line)
        job.status = "failed"
    finally:
        audit.record(
            user=user,
            action="process",
            course=job.detail.get("course", ""),
            files=job.detail.get("files", []),
            status=job.status,
            duration_ms=audit.now_ms() - t0,
            bytes_in=job.detail.get("materials_bytes"),
            job_id=job.id,
        )
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(Path("jobs") / job.id / "work", ignore_errors=True)


@router.get("/{job_id}", dependencies=[Depends(require_auth)])
def get_process(job_id: str) -> dict:
    job = store.get(job_id)
    if job is None or job.kind != "process":
        raise HTTPException(404, "job not found (or expired)")
    return job.snapshot(include_logs=True)


@router.get("/{job_id}/package", dependencies=[Depends(require_auth)])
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


@router.get("/{job_id}/files/{name:path}", dependencies=[Depends(require_auth)])
def get_package_file(job_id: str, name: str) -> Response:
    """One file from the finished package (UI preview / adjust-existing loading)."""
    import io
    import zipfile

    job = store.get(job_id)
    if job is None or job.kind != "process":
        raise HTTPException(404, "job not found (or expired)")
    if job.status != "succeeded" or job._package_bytes is None:  # type: ignore[attr-defined]
        raise HTTPException(409, f"package not ready (status={job.status})")
    safe = sanitize_filename(name)
    try:
        with zipfile.ZipFile(io.BytesIO(job._package_bytes)) as z:  # type: ignore[attr-defined]
            data = z.read(safe)
    except KeyError:
        raise HTTPException(404, f"'{safe}' not in package") from None
    media = "text/plain; charset=utf-8" if safe.endswith((".md", ".json", ".txt")) else "application/octet-stream"
    return Response(content=data, media_type=media)
