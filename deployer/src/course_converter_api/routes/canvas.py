"""Canvas course download + analyze endpoint.

POST /api/v1/canvas/download
  Body: {"course_id": "12345", "canvas_url": "https://learn.tafe.wa.edu.au"}
  -> 200 {
       "job_id": "...",
       "course_name": "...",
       "course_code": "...",
       "markdown": "...",
       "recommendations": "..."
     }

The Canvas token is read from the same `include.py` fallback that
canvas_import.py uses (in-memory, never stored in plain text on disk).
"""
from __future__ import annotations

import threading
import traceback

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import audit
from ..auth import AuthContext, require_auth
from ..config import settings
from ..jobs import Job, store
from ..security import new_job_id

router = APIRouter(prefix="/api/v1/canvas", tags=["canvas"])


class CanvasDownloadRequest(BaseModel):
    course_id: str
    canvas_url: str = "https://learn.tafe.wa.edu.au"
    access_token: str = ""  # optional: overrides the server-side token
    context: str = ""  # optional: what to focus the recommendations on


def _get_canvas_token() -> str | None:
    """Get the Canvas token from include.py (same as canvas_import.py)."""
    try:
        from include import ACCESS_TOKEN
        return ACCESS_TOKEN
    except Exception:
        pass
    import os
    return os.environ.get("CANVAS_ACCESS_TOKEN")


def _run_canvas_download(job: Job, course_id: str, canvas_url: str, access_token: str, context: str, user: str) -> None:
    """Download the course from Canvas, convert to MD, and get LLM recommendations."""
    t0 = audit.now_ms()
    try:
        from .canvas_download import download_course

        # Prefer the user-provided token; fall back to the server-side one.
        token = access_token or _get_canvas_token()
        if not token:
            raise RuntimeError("No Canvas access token — paste one in the token field or set CANVAS_ACCESS_TOKEN on the server")

        result = download_course(canvas_url, course_id, token)

        job.detail["course_name"] = result.course_name
        job.detail["course_code"] = result.course_code
        job.detail["modules"] = len(result.modules)
        job.detail["pages"] = result.total_pages
        job.detail["module_files"] = [
            {"filename": m.filename, "pages": m.page_count} for m in result.modules
        ]

        # Combined markdown (all modules) for LLM review
        all_md = "\n\n---\n\n".join(m.markdown for m in result.modules)

        # LLM recommendations
        recommendations = ""
        try:
            from openai import AzureOpenAI
            client = AzureOpenAI(
                api_key=settings.openai_api_key,
                api_base=settings.openai_endpoint,
                api_version=settings.openai_api_version,
            )
            prompt = (
                f"You are a TAFE course content expert. Review this Canvas course "
                f"('{result.course_name}', code {result.course_code}) and provide "
                f"specific, actionable recommendations for improvement.\n\n"
                f"Focus on: structure/sequence, page clarity, assessment design, "
                f"learner engagement, and alignment with Australian training standards.\n"
                f"{'Focus area: ' + context if context else ''}\n\n"
                f"Course content:\n{all_md[:30000]}\n\n"
                f"Provide your recommendations as a numbered list. Be specific."
            )
            resp = client.chat.completions.create(
                deployment=settings.openai_deployment,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=2000,
                temperature=0.3,
            )
            recommendations = resp.choices[0].message.content or ""
        except Exception as e:
            recommendations = f"(LLM recommendations unavailable: {e})"

        job.detail["markdown"] = all_md
        job.detail["recommendations"] = recommendations
        # Store each module's MD so the UI can load them individually
        job.detail["module_markdowns"] = {m.filename: m.markdown for m in result.modules}
        job.status = "succeeded"
    except BaseException as exc:
        import traceback
        job.log(f"ERROR: {type(exc).__name__}: {exc}")
        for line in traceback.format_exc().splitlines():
            job.log(line)
        job.status = "failed"
    finally:
        audit.record(
            user=user,
            action="canvas_download",
            course=job.detail.get("course_name", ""),
            files=[f"course:{course_id}"],
            status=job.status,
            duration_ms=audit.now_ms() - t0,
            bytes_in=0,
            job_id=job.id,
        )


@router.post("/download", dependencies=[Depends(require_auth)])
async def download(req: CanvasDownloadRequest, identity: AuthContext = Depends(require_auth)) -> dict:
    """Download a Canvas course, convert to MD, and get LLM recommendations."""
    job = Job(
        id=new_job_id(),
        kind="canvas_download",
        status="queued",
        detail={
            "course_id": req.course_id,
            "canvas_url": req.canvas_url,
            "user": identity.upn,
        },
    )
    store.add(job)
    job.status = "running"
    threading.Thread(
        target=_run_canvas_download,
        args=(job, req.course_id, req.canvas_url, req.access_token, req.context, identity.upn),
        daemon=True,
    ).start()
    return {"job_id": job.id, "status": job.status}


@router.get("/download/{job_id}", dependencies=[Depends(require_auth)])
def get_canvas_download(job_id: str) -> dict:
    """Get the status/result of a Canvas download job."""
    job = store.get(job_id)
    if job is None or job.kind != "canvas_download":
        raise HTTPException(404, "job not found (or expired)")
    result = job.snapshot(include_logs=True)
    if job.status == "succeeded":
        result["markdown"] = job.detail.get("markdown", "")
        result["recommendations"] = job.detail.get("recommendations", "")
        result["module_files"] = job.detail.get("module_files", [])
        result["module_markdowns"] = job.detail.get("module_markdowns", {})
    return result
