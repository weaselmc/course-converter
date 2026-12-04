"""Job archive endpoints — browse + download the runs you've kept for analysis.

Each processed job keeps, under jobs/<id>/:
  materials/   the uploaded source files (KADs, LAP, …)
  output/      the generated MD files
  llm/         calls.jsonl + calls.json (every model call: system, user, response)
  meta.json    course, status, files, issues, model, timestamps
  archive.zip  a single bundle of the above (inputs/ output/ llm/ meta.json)

Endpoints:
  GET /api/v1/jobs                     -> list every job on disk (newest first)
  GET /api/v1/jobs/{id}                -> one job's meta + file tree
  GET /api/v1/jobs/{id}/archive        -> download the full archive.zip
  GET /api/v1/jobs/{id}/llm            -> the LLM call log (JSON)
  GET /api/v1/jobs/{id}/file/{name}    -> a single file (e.g. output/welcome.md)
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, Response

from ..auth import require_auth
from ..security import assert_within, sanitize_filename

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])

JOBS_ROOT = Path("jobs")


def _job_dir(job_id: str) -> Path:
    safe = sanitize_filename(job_id)
    d = JOBS_ROOT / safe
    assert_within(JOBS_ROOT, d)
    if not d.exists() or not d.is_dir():
        raise HTTPException(404, f"job '{job_id}' not found on disk")
    return d


def _list_files(base: Path, prefix: str) -> list[dict]:
    out = []
    if not base.exists():
        return out
    for p in sorted(base.rglob("*")):
        if p.is_file():
            out.append({
                "path": f"{prefix}/{p.relative_to(base)}" if prefix else str(p.relative_to(base)),
                "size": p.stat().st_size,
            })
    return out


@router.get("", dependencies=[Depends(require_auth)])
def list_jobs() -> dict:
    """List every job archive on disk, newest first."""
    if not JOBS_ROOT.exists():
        return {"jobs": []}
    jobs = []
    for d in sorted(JOBS_ROOT.iterdir(), reverse=True):
        if not d.is_dir():
            continue
        meta_path = d / "meta.json"
        meta = {}
        if meta_path.exists():
            import json
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        has_archive = (d / "archive.zip").exists()
        llm_calls = 0
        llm_json = d / "llm" / "calls.json"
        if llm_json.exists():
            import json
            try:
                llm_calls = len(json.loads(llm_json.read_text(encoding="utf-8")))
            except Exception:
                llm_calls = 0
        jobs.append({
            "id": d.name,
            "status": meta.get("status", ""),
            "course": meta.get("course", ""),
            "created": meta.get("created", ""),
            "generated_at": meta.get("generated_at", ""),
            "model": meta.get("model", ""),
            "user": meta.get("user", ""),
            "materials": _list_files(d / "materials", "inputs"),
            "output": _list_files(d / "output", "output"),
            "llm_calls": llm_calls,
            "has_archive": has_archive,
            "archive_bytes": (d / "archive.zip").stat().st_size if has_archive else 0,
        })
    return {"jobs": jobs}


@router.get("/{job_id}", dependencies=[Depends(require_auth)])
def job_detail(job_id: str) -> dict:
    d = _job_dir(job_id)
    import json
    meta = {}
    if (d / "meta.json").exists():
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    return {
        "id": job_id,
        "meta": meta,
        "materials": _list_files(d / "materials", "inputs"),
        "output": _list_files(d / "output", "output"),
        "llm": _list_files(d / "llm", "llm"),
        "has_archive": (d / "archive.zip").exists(),
    }


@router.get("/{job_id}/archive", dependencies=[Depends(require_auth)])
def download_archive(job_id: str) -> Response:
    d = _job_dir(job_id)
    archive = d / "archive.zip"
    if not archive.exists():
        raise HTTPException(404, "archive not built for this job")
    return Response(
        content=archive.read_bytes(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="course-{job_id}-archive.zip"'},
    )


@router.get("/{job_id}/llm", dependencies=[Depends(require_auth)])
def llm_log(job_id: str, format: str = "json") -> Response:
    """The full LLM call log. format=json (default) or jsonl."""
    d = _job_dir(job_id)
    name = "calls.jsonl" if format == "jsonl" else "calls.json"
    f = d / "llm" / name
    if not f.exists():
        # fall back to the other format
        f = d / "llm" / ("calls.json" if name == "calls.jsonl" else "calls.jsonl")
        if not f.exists():
            raise HTTPException(404, "no LLM log for this job")
    return Response(content=f.read_bytes(), media_type="application/json")


def _safe_relpath(name: str) -> str:
    """Sanitise a sub-path (e.g. 'output/welcome.md') — allow subdirs, block
    traversal + absolute paths. Returns a POSIX relative path."""
    import posixpath
    p = posixpath.normpath((name or "").replace("\\", "/"))
    if p.startswith("/") or p in ("..", ".") or "/../" in "/" + p:
        raise HTTPException(400, "unsafe path")
    if ".." in p.split("/"):
        raise HTTPException(400, "unsafe path")
    return p


@router.get("/{job_id}/file/{name:path}", dependencies=[Depends(require_auth)])
def job_file(job_id: str, name: str) -> Response:
    """A single file from the job (inputs/<name> | output/<name> | llm/<name>).

    Note: the display name 'inputs/' maps to the on-disk 'materials/' dir."""
    d = _job_dir(job_id)
    rel = _safe_relpath(name)
    # 'inputs/' is the display name; the files live under 'materials/' on disk.
    if rel.startswith("inputs/") or rel == "inputs":
        rel = "materials/" + rel[len("inputs/"):]
    target = d / rel
    assert_within(d, target)
    if not target.exists() or not target.is_file():
        raise HTTPException(404, f"'{name}' not in this job")
    media = "text/plain; charset=utf-8" if rel.endswith((".md", ".json", ".jsonl", ".txt")) else "application/octet-stream"
    return Response(content=target.read_bytes(), media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{rel.split("/")[-1]}"'})
