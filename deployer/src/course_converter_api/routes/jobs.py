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

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from ..auth import is_admin, require_auth
from ..jobs import jobs_root
from ..security import assert_within, sanitize_filename
from fastapi import Depends

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])

# Single source of truth for the job-archive root (respects CC_JOBS_DIR),
# shared with the download + history routes.
JOBS_ROOT = jobs_root()


def _upn(email) -> str:
    """Normalise an auth identity (AuthContext or a bare string) to its email."""
    if email is None:
        return ""
    return str(getattr(email, "upn", None) or email or "").strip().lower()


def current_upn(email=Depends(require_auth)) -> str:
    """FastAPI dependency: the caller's email as a plain string (the auth layer
    returns an AuthContext; routes here want just the upn)."""
    return _upn(email)


def _owner_of(d: Path) -> str:
    """The job's owner email (from meta.json), lowercased; '' if unknown."""
    meta_path = d / "meta.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            return (meta.get("owner") or meta.get("user") or "").strip().lower()
        except Exception:
            pass
    return ""


def _can_view(email, owner: str) -> bool:
    """A user may view a job if it's theirs, or they are the admin."""
    e = _upn(email)
    if is_admin(e):
        return True
    if not owner:
        # Legacy job with no owner recorded — allow (can't attribute it).
        return True
    return e == owner


def _authorize(job_id: str, email: str) -> Path:
    """Resolve the job dir on disk + enforce the owner gate (404)."""
    safe = sanitize_filename(job_id)
    d = JOBS_ROOT / safe
    assert_within(JOBS_ROOT, d)
    if not d.exists() or not d.is_dir():
        raise HTTPException(404, f"job '{job_id}' not found")
    if not _can_view(email, _owner_of(d)):
        # 404 (not 403) so we don't leak which job IDs exist for others.
        raise HTTPException(404, f"job '{job_id}' not found")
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
def list_jobs(email: str = Depends(current_upn)) -> dict:
    """List the job archives you own, newest first (admin sees all). Merges the
    on-disk jobs with any durable Blob-backed jobs (whose local disk was wiped)."""
    admin = is_admin(_upn(email))
    jobs = []
    seen: set[str] = set()
    if JOBS_ROOT.exists():
        for d in sorted(JOBS_ROOT.iterdir(), reverse=True):
            if not d.is_dir():
                continue
            owner = _owner_of(d)
            if not _can_view(email, owner):
                continue
            meta = {}
            if (d / "meta.json").exists():
                try:
                    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
                except Exception:
                    meta = {}
            has_archive = (d / "archive.zip").exists()
            has_package = (d / "package.zip").exists()
            llm_calls = 0
            llm_json = d / "llm" / "calls.json"
            if llm_json.exists():
                try:
                    llm_calls = len(json.loads(llm_json.read_text(encoding="utf-8")))
                except Exception:
                    llm_calls = 0
            seen.add(d.name)
            jobs.append({
                "id": d.name,
                "status": meta.get("status", ""),
                "course": meta.get("course", ""),
                "created": meta.get("created", ""),
                "generated_at": meta.get("generated_at", ""),
                "model": meta.get("model", ""),
                "user": meta.get("user", ""),
                "owner": owner,
                "source": "disk",
                "package_available": has_package,
                "materials": _list_files(d / "materials", "inputs"),
                "output": _list_files(d / "output", "output"),
                "llm_calls": llm_calls,
                "has_archive": has_archive,
                "archive_bytes": (d / "archive.zip").stat().st_size if has_archive else 0,
            })
    # Merge durable Blob-backed jobs not already listed from disk.
    try:
        from .. import blobstore
        for bj in blobstore.list_durable_jobs():
            if bj["id"] in seen:
                continue
            if not _can_view(email, ""):  # blob jobs have no owner recorded
                continue
            seen.add(bj["id"])
            jobs.append({
                "id": bj["id"],
                "status": "succeeded",
                "course": "",
                "created": bj.get("created", ""),
                "generated_at": "",
                "model": "",
                "user": "",
                "owner": "",
                "source": "blob",
                "package_available": True,
                "materials": [],
                "output": [],
                "llm_calls": 0,
                "has_archive": True,
                "archive_bytes": 0,
            })
    except Exception:
        pass
    # Newest first (disk jobs use an epoch float; blob jobs an ISO string — sort
    # by the created field best-effort).
    jobs.sort(key=lambda j: str(j.get("created") or ""), reverse=True)
    return {"jobs": jobs, "is_admin": admin}


@router.get("/{job_id}", dependencies=[Depends(require_auth)])
def job_detail(job_id: str, email: str = Depends(current_upn)) -> dict:
    d = _authorize(job_id, email)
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
def download_archive(job_id: str, email: str = Depends(current_upn)) -> Response:
    d = _authorize(job_id, email)
    archive = d / "archive.zip"
    if not archive.exists():
        raise HTTPException(404, "archive not built for this job")
    return Response(
        content=archive.read_bytes(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="course-{job_id}-archive.zip"'},
    )


@router.get("/{job_id}/llm", dependencies=[Depends(require_auth)])
def llm_log(job_id: str, email: str = Depends(current_upn), format: str = "json") -> Response:
    """The full LLM call log. format=json (default) or jsonl."""
    d = _authorize(job_id, email)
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
def job_file(job_id: str, name: str, email: str = Depends(current_upn)) -> Response:
    """A single file from the job (inputs/<name> | output/<name> | llm/<name>).

    Note: the display name 'inputs/' maps to the on-disk 'materials/' dir."""
    d = _authorize(job_id, email)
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


# ── Admin: transfer a job to another person ───────────────────────────────────
from pydantic import BaseModel
import re as _re


class TransferRequest(BaseModel):
    to: str
    note: str = ""


def _valid_user_email(email: str) -> bool:
    """A syntactically valid address on the allowed TAFE domain."""
    from ..config import settings
    dom = (settings.login_allowed_domain or "").strip().lower()
    e = (email or "").strip().lower()
    if not _re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e):
        return False
    if dom:
        return e.endswith("@" + dom)
    return True


def _repoint_blob_owner(job_id: str, new_owner: str, meta_extra: dict) -> bool:
    """Best-effort: update the owner inside the durable blob's archive.zip
    meta.json + re-upload (so a transferred job stays owned by the new person
    even after the local disk is wiped). Returns True on success."""
    try:
        from .. import blobstore
        container = blobstore._container()
        data = blobstore.download_blob(container, f"{job_id}/archive.zip")
        if data is None:
            return False
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.namelist():
                if item != "meta.json":
                    zout.writestr(item, zin.read(item))
                else:
                    m = json.loads(zin.read(item).decode("utf-8"))
                    m["owner"] = new_owner
                    m["user"] = new_owner
                    m.update(meta_extra)
                    zout.writestr("meta.json", json.dumps(m, ensure_ascii=False, indent=2))
        blobstore.upload_bytes(container, f"{job_id}/archive.zip", buf.getvalue(), "application/zip")
        return True
    except Exception:
        return False


@router.post("/{job_id}/transfer", dependencies=[Depends(require_auth)])
def transfer_job(
    job_id: str,
    req: TransferRequest,
    email: str = Depends(current_upn),
) -> dict:
    """Admin: re-attribute a job to another TAFE user. Updates the on-disk
    meta.json (the source of truth for the History list + owner gate), the
    live in-memory job if it's still around, and — best effort — the durable
    blob's archive meta. The original owner is preserved for audit."""
    from .. import audit
    from ..config import settings
    from ..jobs import store

    if not is_admin(_upn(email)):
        raise HTTPException(403, "only the admin can transfer a job")
    new_owner = (req.to or "").strip()
    if not _valid_user_email(new_owner):
        raise HTTPException(422, f"'{req.to}' is not a valid {settings.login_allowed_domain} address")
    if not userstore.is_allowed(new_owner):
        raise HTTPException(422, f"'{new_owner}' is not on the sign-in allow-list — add them first (People tab)")
    new_owner = new_owner.lower()

    from datetime import datetime, timezone
    now_iso = datetime.now(timezone.utc).isoformat()
    meta_extra = {
        "transferred_to": new_owner,
        "transferred_by": _upn(email),
        "transferred_at": now_iso,
        "transfer_note": (req.note or "").strip(),
    }

    # 1. On-disk meta.json (primary source of truth).
    safe = sanitize_filename(job_id)
    d = JOBS_ROOT / safe
    assert_within(JOBS_ROOT, d)
    updated_disk = False
    if (d / "meta.json").exists():
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        original = meta.get("owner") or meta.get("user") or ""
        meta_extra["transferred_from"] = original
        meta["owner"] = new_owner
        meta["user"] = new_owner
        meta.update(meta_extra)
        (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        updated_disk = True
    else:
        meta_extra["transferred_from"] = ""

    # 2. Live in-memory job (if still in the store) — keep its owner in sync.
    job = store.get(job_id)
    if job is not None:
        job.owner = new_owner
        job.detail["owner"] = new_owner

    # 3. Durable blob (best effort) — so the transfer survives a disk wipe.
    updated_blob = _repoint_blob_owner(job_id, new_owner, meta_extra)

    # 4. Audit trail.
    try:
        audit.record(
            user=_upn(email),
            action="job_transfer",
            course="",
            files=[],
            status="ok" if (updated_disk or updated_blob) else "no_job",
            duration_ms=0,
            job_id=job_id,
            detail={
                "from": meta_extra.get("transferred_from", ""),
                "to": new_owner,
                "note": meta_extra.get("transfer_note", ""),
                "updated_disk": updated_disk,
                "updated_blob": updated_blob,
            },
        )
    except Exception:
        pass

    if not updated_disk and not updated_blob:
        raise HTTPException(404, f"job '{job_id}' not found on disk or in Blob storage")
    return {
        "job_id": job_id,
        "transferred_from": meta_extra.get("transferred_from", ""),
        "transferred_to": new_owner,
        "transferred_by": meta_extra.get("transferred_by", ""),
        "updated_disk": updated_disk,
        "updated_blob": updated_blob,
    }
