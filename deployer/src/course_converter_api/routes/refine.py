"""Refine endpoints — adjust a previously generated MD page.

POST /api/v1/refine/preview   (sync)  multipart: markdown (.md file)
     -> {filename, module, pages:[{order,title,slug,type,points,...}]}

POST /api/v1/refine           (job)   multipart: markdown (.md file),
                                      page (selector: order/slug/title),
                                      instruction (text),
                                      source_docs? (optional pdf/docx/pptx
                                      files as the factual authority)
     -> 202 {job_id}
GET  /api/v1/refine/{job_id}
GET  /api/v1/refine/{job_id}/result  -> refined .md (text/markdown)

The refined file replaces ONLY the selected page block; every other block,
the module header and the directive fields are preserved.
"""
from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from .. import audit
from ..auth import AuthContext, require_auth
from ..config import settings
from ..jobs import Job, store
from ..security import new_job_id, sanitize_filename

router = APIRouter(prefix="/api/v1/refine", tags=["refine"])

MAX_MD_MB = 5


@router.post("/preview", dependencies=[Depends(require_auth)])
async def refine_preview(
    markdown: UploadFile = File(..., description="a previously generated session/welcome .md file"),
) -> dict:
    from processor.refine import list_pages

    data = await markdown.read()
    if not data:
        raise HTTPException(422, "markdown upload is empty")
    if len(data) > MAX_MD_MB * 1024 * 1024:
        raise HTTPException(413, f"markdown file exceeds {MAX_MD_MB} MB")
    name = sanitize_filename(markdown.filename or "session.md")
    if not name.lower().endswith(".md"):
        raise HTTPException(422, "expected a .md file (previously generated output)")
    try:
        return list_pages(data.decode("utf-8"), name)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, f"could not parse markdown: {exc}") from exc


@router.post("", status_code=202, dependencies=[Depends(require_auth)])
async def refine(
    markdown: UploadFile = File(..., description="a previously generated .md file"),
    page: str = Form(..., description="page selector: order (e.g. '2'), slug, or title"),
    instruction: str = Form(..., description="what to adjust, e.g. 'change Q2 to be about alkalinity'"),
    source_docs: list[UploadFile] | None = File(None, description="optional source pdf/docx/pptx as the factual authority"),
    identity: AuthContext = Depends(require_auth),
) -> dict:
    data = await markdown.read()
    if not data:
        raise HTTPException(422, "markdown upload is empty")
    if len(data) > MAX_MD_MB * 1024 * 1024:
        raise HTTPException(413, f"markdown file exceeds {MAX_MD_MB} MB")
    name = sanitize_filename(markdown.filename or "session.md")
    if not name.lower().endswith(".md"):
        raise HTTPException(422, "expected a .md file (previously generated output)")
    if not instruction or not instruction.strip():
        raise HTTPException(422, "an adjustment instruction is required")

    docs: list[tuple[str, bytes]] = []
    if source_docs:
        for mf in source_docs:
            d = await mf.read()
            if not d:
                continue
            docs.append((sanitize_filename(mf.filename or "doc"), d))

    job = Job(
        id=new_job_id(),
        kind="process",  # shared store; kind kept distinct by detail
        status="queued",
        detail={
            "refine": True,
            "filename": name,
            "page": page,
            "instruction": instruction,
            "source_docs": [n for n, _ in docs],
            "md_bytes": len(data),
            "user": identity.upn,
        },
    )
    store.add(job)
    job.status = "running"
    threading.Thread(
        target=_run_refine,
        args=(job, name, data, page, instruction, docs, identity.upn),
        daemon=True,
    ).start()
    return {"job_id": job.id, "status": job.status}


def _run_refine(
    job: Job,
    name: str,
    md_bytes: bytes,
    page: str,
    instruction: str,
    docs: list[tuple[str, bytes]],
    user: str,
) -> None:
    import tempfile
    from pathlib import Path

    t0 = audit.now_ms()
    tmp = Path(tempfile.mkdtemp(prefix="cc-refine-"))
    try:
        from processor.refine import refine_page

        source_docs = None
        if docs:
            from processor.extract import ingest

            for n, d in docs:
                (tmp / n).write_bytes(d)
            source_docs = ingest([str(tmp / n) for n, _ in docs])

        text, report = refine_page(
            md_bytes.decode("utf-8"),
            name,
            page,
            instruction,
            docs=source_docs,
        )
        job.detail["refine_report"] = report
        job.detail["page_title"] = report["page_title"]
        job.detail["course"] = report.get("module_title", "") or name
        job._refined_md = text  # type: ignore[attr-defined]
        job.package_name = f"refined-{name}"
        job.status = "succeeded"
    except BaseException as exc:  # noqa: BLE001
        job.log(f"ERROR: {type(exc).__name__}: {exc}")
        job.status = "failed"
    finally:
        audit.record(
            user=user,
            action="refine",
            course=job.detail.get("filename", name),
            files=[name] + [n for n, _ in docs],
            status=job.status,
            duration_ms=audit.now_ms() - t0,
            bytes_in=job.detail.get("md_bytes"),
            job_id=job.id,
            detail={"page": page, "instruction": instruction[:300]},
        )
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)


@router.get("/{job_id}", dependencies=[Depends(require_auth)])
def get_refine(job_id: str) -> dict:
    job = store.get(job_id)
    if job is None or not job.detail.get("refine"):
        raise HTTPException(404, "job not found (or expired)")
    return job.snapshot(include_logs=True)


@router.get("/{job_id}/result", dependencies=[Depends(require_auth)])
def download_refined(job_id: str) -> Response:
    job = store.get(job_id)
    if job is None or not job.detail.get("refine"):
        raise HTTPException(404, "job not found (or expired)")
    if job.status != "succeeded":
        raise HTTPException(409, f"refine not ready (status={job.status})")
    text = getattr(job, "_refined_md", None)
    if text is None:
        raise HTTPException(409, "refined markdown missing")
    return Response(
        content=text.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="refined-{sanitize_filename(job.detail.get("filename", "session.md"))}"'},
    )
