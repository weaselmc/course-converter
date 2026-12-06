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
    materials: list[UploadFile] = File([], description="pdf/docx/pptx files or a ZIP of them (multiple allowed)"),
    lap_file: UploadFile | None = File(None, description="the Learning & Assessment Plan document (required)"),
    staff_photo: UploadFile | None = File(None, description="lecturer/staff photo (jpg/png/bmp)"),
    course_context: str | None = Form(None, description="course context: notes, scheduling, lab times, and/or URLs"),
    course_hint: str | None = Form(None, description="legacy: course title/shape hint (use course_context instead)"),
    course_urls: str | None = Form(None, description="legacy: further-reading URLs (use course_context instead)"),
    identity: AuthContext = Depends(require_auth),
) -> dict:
    if not materials and not lap_file:
        raise HTTPException(422, "at least one source document, or a LAP, is required")
    if lap_file is None:
        raise HTTPException(422, "a Learning & Assessment Plan (LAP) is required — select it in the LAP slot")

    total = 0
    files: list[tuple[str, bytes]] = []
    lap_filename = ""
    staff_photo_name = ""

    # LAP: required, first (so it's the authoritative document).
    if lap_file is not None:
        data = await lap_file.read()
        if not data:
            raise HTTPException(422, "the LAP file is empty")
        name = sanitize_filename(lap_file.filename or "LAP.docx")
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if f".{ext}" not in ALLOWED_EXT:
            raise HTTPException(422, f"unsupported LAP file type '.{ext}' ({name}) — use pdf/doc/docx")
        lap_filename = name
        total += len(data)
        files.append((name, data))

    # Staff photo: optional, must be an image.
    if staff_photo is not None:
        data = await staff_photo.read()
        if not data:
            raise HTTPException(422, "the staff photo file is empty")
        name = sanitize_filename(staff_photo.filename or "lecturer.jpg")
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if f".{ext}" not in (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"):
            raise HTTPException(422, f"staff photo must be jpg/jpeg/png/bmp (got '.{ext}')")
        staff_photo_name = name
        total += len(data)
        files.append((name, data))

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
            "lap_file": lap_filename,
            "staff_photo": staff_photo_name,
            "course_hint": course_hint or "",
            "user": identity.upn,
        },
        owner=identity.upn,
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
        args=(job, files, course_context or "", identity.upn, lap_filename, staff_photo_name),
        daemon=True,
    ).start()
    return {"job_id": job.id, "status": job.status}


def _run_process(job: Job, files: list[tuple[str, bytes]], context: str, user: str,
                 lap_filename: str = "", staff_photo: str = "",
                 input_dir: str | None = None) -> None:
    """Run the pipeline. `input_dir` lets a re-run reuse a previous job's
    materials instead of re-uploading; otherwise `files` are materialized
    into a temp dir (and kept under jobs/<id>/materials for future re-runs)."""
    import shutil
    import tempfile
    import zipfile
    from pathlib import Path

    t0 = audit.now_ms()
    keep = Path("jobs") / job.id / "materials"
    reuse_dir = Path(input_dir) if input_dir else None
    tmp = Path(tempfile.mkdtemp(prefix="cc-materials-"))
    report = None
    try:
        from processor.cli import run_pipeline

        if reuse_dir is None:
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
            # Persist the materials so a re-run can reuse them without re-upload.
            keep.mkdir(parents=True, exist_ok=True)
            shutil.copytree(tmp, keep, dirs_exist_ok=True)
        else:
            tmp = reuse_dir  # re-run: use the previous job's materials as-is

        out = Path("jobs") / job.id / "package.zip"
        out.parent.mkdir(parents=True, exist_ok=True)

        report = run_pipeline(str(tmp), str(out), course_context=context,
                              lap_filename=lap_filename, staff_photo=staff_photo)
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
        # Build the analysis archive (inputs + output + LLM logs + meta) BEFORE
        # cleaning up the temp dir, so the operator can pull it back and study
        # what the pipeline did — for good runs and failures alike.
        try:
            _build_job_archive(job, report)
        except Exception as _ae:  # never let archiving break the job result
            job.log(f"archive warning: {_ae}")
        # Durable backup: also push the archive to Blob storage so it survives
        # the app's ephemeral local disk (scale-to-zero / redeploy). Best-effort.
        try:
            from pathlib import Path
            from .. import blobstore
            if blobstore.upload_job_archive(job.id, Path("jobs") / job.id):
                job.log("archive backed up to Blob storage (durable)")
        except Exception as _be:
            job.log(f"blob backup skipped: {_be}")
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
        # Only clean the temp dir we created ourselves; a re-run's shared dir
        # (jobs/<prev>/materials) is kept for future re-runs.
        if reuse_dir is None:
            shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(Path("jobs") / job.id / "work", ignore_errors=True)


def _build_job_archive(job: Job, report) -> None:
    """Assemble jobs/<id>/archive.zip — everything needed to analyse a run:

      inputs/   the uploaded source files (already at jobs/<id>/materials)
      output/   the generated MD files + the course package ZIP
      llm/      calls.jsonl — every model call (system + user + response)
      meta.json course, status, files, issues, timestamps, model, context

    Works for succeeded AND failed jobs (so failures can be studied too).
    """
    import io
    import json
    import shutil
    import zipfile
    from datetime import datetime, timezone
    from pathlib import Path

    jdir = Path("jobs") / job.id
    jdir.mkdir(parents=True, exist_ok=True)

    # 1. Output: extract the package's MD files (and the ZIP itself).
    out_dir = jdir / "output"
    out_dir.mkdir(exist_ok=True)
    pkg = jdir / "package.zip"
    pkg_bytes = getattr(job, "_package_bytes", None)
    if pkg_bytes:
        with zipfile.ZipFile(io.BytesIO(pkg_bytes)) as z:
            for name in z.namelist():
                if name.endswith(".md") and not name.endswith("/"):
                    target = out_dir / name
                    assert_within(out_dir, target)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(z.read(name))
    elif pkg.exists():
        with zipfile.ZipFile(pkg) as z:
            for name in z.namelist():
                if name.endswith(".md") and not name.endswith("/"):
                    target = out_dir / name
                    assert_within(out_dir, target)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(z.read(name))

    # 2. LLM logs.
    llm_dir = jdir / "llm"
    llm_dir.mkdir(exist_ok=True)
    calls = []
    if report is not None and getattr(report, "llm_log", None):
        calls = report.llm_log
    with (llm_dir / "calls.jsonl").open("w", encoding="utf-8") as f:
        for c in calls:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    with (llm_dir / "calls.json").open("w", encoding="utf-8") as f:
        json.dump(calls, f, ensure_ascii=False, indent=2)

    # 3. Meta.
    meta = {
        "job_id": job.id,
        "status": job.status,
        "created": job.created,
        "course": job.detail.get("course", ""),
        "files": job.detail.get("files", []),
        "lap_file": job.detail.get("lap_file", ""),
        "staff_photo": job.detail.get("staff_photo", ""),
        "context": job.detail.get("course_hint", ""),
        "user": job.detail.get("user", ""),
        "owner": job.owner or job.detail.get("user", ""),
        "model": getattr(report, "model", "") if report is not None else "",
        "prompt_version": getattr(report, "prompt_version", "") if report is not None else "",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "issues": job.detail.get("issues", []),
        "llm_call_count": len(calls),
        "log_tail": list(job.logs)[-200:],
    }
    (jdir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # 4. Bundle into archive.zip (materials + output + llm + meta).
    archive = jdir / "archive.zip"
    if archive.exists():
        archive.unlink()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for sub, arc_prefix in (("materials", "inputs"), ("output", "output"), ("llm", "llm")):
            d = jdir / sub
            if d.exists():
                for p in sorted(d.rglob("*")):
                    if p.is_file():
                        z.write(p, f"{arc_prefix}/{p.relative_to(d)}")
        (jdir / "meta.json").exists() and z.write(jdir / "meta.json", "meta.json")
    job.detail["archive"] = str(archive)
    job.log(f"[archive] {archive.name} ({archive.stat().st_size:,} bytes, {len(calls)} LLM calls)")


@router.get("/{job_id}", dependencies=[Depends(require_auth)])
def get_process(job_id: str) -> dict:
    job = store.get(job_id)
    if job is None or job.kind != "process":
        # Fall back to the on-disk meta (survives the in-memory TTL / app sleep).
        from ..jobs import disk_job_meta
        meta = disk_job_meta(job_id)
        if meta is not None:
            return meta
        raise HTTPException(404, "job not found (or expired)")
    return job.snapshot(include_logs=True)
@router.get("/{job_id}/package", dependencies=[Depends(require_auth)])
def download_package(job_id: str) -> Response:
    """Download the generated course package. Serves the in-memory job's
    package if present, else falls back to the on-disk jobs/<id>/package.zip
    (which survives the in-memory TTL and an App Service sleep)."""
    from ..jobs import disk_job_meta, disk_package_bytes

    job = store.get(job_id)
    if job is not None and job.kind == "process" and job.status == "succeeded":
        pkg = getattr(job, "_package_bytes", None)
        if pkg:
            name = job.package_name or "course-package.zip"
            return Response(
                content=pkg,
                media_type="application/zip",
                headers={"Content-Disposition": f'attachment; filename="{name}"'},
            )
    # Fallback: the package persisted on disk at jobs/<id>/package.zip.
    pkg = disk_package_bytes(job_id)
    if pkg is not None:
        meta = disk_job_meta(job_id) or {}
        name = "course-package.zip"
        if meta.get("course"):
            from ..security import sanitize_filename
            name = sanitize_filename(f"{meta['course']}-package.zip")
        return Response(
            content=pkg,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    # Last resort: the durable copy in Blob storage (survives redeploys + the
    # ephemeral app disk being wiped).
    from .. import blobstore
    pkg = blobstore.download_job_package(job_id)
    if pkg is not None:
        name = "course-package.zip"
        meta = disk_job_meta(job_id) or {}
        if meta.get("course"):
            from ..security import sanitize_filename
            name = sanitize_filename(f"{meta['course']}-package.zip")
        return Response(
            content=pkg,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    meta = disk_job_meta(job_id)
    if meta is None:
        raise HTTPException(404, "job not found (or expired) and no on-disk package")
    raise HTTPException(409, f"package not ready (status={meta.get('status')})")


@router.get("/{job_id}/files/{name:path}", dependencies=[Depends(require_auth)])
def get_package_file(job_id: str, name: str) -> Response:
    """One file from the finished package (UI preview / adjust-existing loading).
    Serves from the in-memory job's package, else the on-disk package.zip."""
    import io
    import zipfile

    job = store.get(job_id)
    pkg_bytes = None
    if job is not None and job.kind == "process" and job.status == "succeeded":
        pkg_bytes = getattr(job, "_package_bytes", None)
    if pkg_bytes is None:
        from ..jobs import disk_package_bytes
        pkg_bytes = disk_package_bytes(job_id)
    if pkg_bytes is None:
        meta = None
        from ..jobs import disk_job_meta
        meta = disk_job_meta(job_id)
        if meta is None:
            raise HTTPException(404, "job not found (or expired) and no on-disk package")
        raise HTTPException(409, f"package not ready (status={meta.get('status')})")
    safe = sanitize_filename(name)
    try:
        with zipfile.ZipFile(io.BytesIO(pkg_bytes)) as z:
            data = z.read(safe)
    except KeyError:
        raise HTTPException(404, f"'{safe}' not in package") from None
    media = "text/plain; charset=utf-8" if safe.endswith((".md", ".json", ".txt")) else "application/octet-stream"
    return Response(content=data, media_type=media)


# ── re-run + compare ──────────────────────────────────────────────────────────
# NOTE: registered before the /{job_id} path routes would collide, but FastAPI
# resolves the literal "re-run" and "diff" segments first, so order is fine here.

from pydantic import BaseModel


class ReRunRequest(BaseModel):
    job_id: str
    context: str = ""


@router.post("/re-run", status_code=202, dependencies=[Depends(require_auth)])
async def rerun(req: ReRunRequest, identity: AuthContext = Depends(require_auth)) -> dict:
    """Re-run a previous job's materials with (optionally) a new context.
    The source docs are reused from jobs/<prev>/materials (no re-upload)."""
    from pathlib import Path as _P

    prev = store.get(req.job_id)
    if prev is None or prev.kind != "process":
        raise HTTPException(404, "previous job not found (or expired)")
    if prev.status != "succeeded":
        raise HTTPException(409, f"previous job did not succeed (status={prev.status})")

    materials_dir = _P("jobs") / prev.id / "materials"
    if not materials_dir.exists() or not any(materials_dir.iterdir()):
        raise HTTPException(
            409,
            "materials for that job are no longer on disk — re-upload the documents and process again.",
        )

    job = Job(
        id=new_job_id(),
        kind="process",
        status="queued",
        detail={
            "re_run_of": prev.id,
            "materials_bytes": prev.detail.get("materials_bytes"),
            "files": prev.detail.get("files", []),
            "lap_file": prev.detail.get("lap_file", ""),
            "staff_photo": prev.detail.get("staff_photo", ""),
            "course_hint": req.context,
            "user": identity.upn,
        },
        owner=prev.owner or email,
    )
    store.add(job)
    job.status = "running"
    threading.Thread(
        target=_run_process,
        args=(job, [], req.context, identity.upn,
              prev.detail.get("lap_file", ""), prev.detail.get("staff_photo", ""),
              str(materials_dir)),
        daemon=True,
    ).start()
    return {"job_id": job.id, "status": job.status, "re_run_of": prev.id}


@router.get("/{job_id}/diff", dependencies=[Depends(require_auth)])
def compare(job_id: str, with_id: str = "") -> dict:
    """Side-by-side (unified) diff of two succeeded jobs, file by file."""
    import difflib
    import io
    import zipfile

    job = store.get(job_id)
    other = store.get(with_id) if with_id else None
    if job is None or job.kind != "process" or job.status != "succeeded" or job._package_bytes is None:
        raise HTTPException(404, "job not found or not succeeded")
    if other is None or other.kind != "process" or other.status != "succeeded" or other._package_bytes is None:
        raise HTTPException(404, "comparison job not found or not succeeded")

    def read_md(job: Job) -> dict[str, str]:
        files: dict[str, str] = {}
        with zipfile.ZipFile(io.BytesIO(job._package_bytes)) as z:  # type: ignore[attr-defined]
            for name in z.namelist():
                if name.endswith(".md"):
                    files[name] = z.read(name).decode("utf-8", errors="replace")
        return files

    before = read_md(other)
    after = read_md(job)
    diffs = []
    for name in sorted(set(before) | set(after)):
        ta, tb = before.get(name, ""), after.get(name, "")
        if ta == tb:
            diffs.append({"file": name, "changed": False})
        else:
            lines = list(difflib.unified_diff(
                ta.splitlines(), tb.splitlines(),
                fromfile=f"{name} (before)", tofile=f"{name} (after)", lineterm="",
            ))
            diffs.append({"file": name, "changed": True, "diff": lines,
                          "added": sum(1 for l in lines if l.startswith("+") and not l.startswith("+++")),
                          "removed": sum(1 for l in lines if l.startswith("-") and not l.startswith("---")),
                          })
    return {"job_id": job_id, "with": with_id, "files": diffs}
