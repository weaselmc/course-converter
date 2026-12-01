"""Usage & course tracking endpoints (all behind require_auth).

GET /api/v1/audit           -> recent runs (newest first), filterable
GET /api/v1/audit/courses   -> distinct courses with run counts/users
GET /api/v1/audit/export    -> the raw JSONL as a downloadable file

Storage is app disk (ephemeral by design for now) — pull the export
regularly if you need a durable copy. A persistent backend can be swapped
in behind the same two functions (audit.read_all / audit.record).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from .. import audit
from ..auth import require_auth

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])


@router.get("", dependencies=[Depends(require_auth)])
def list_runs(
    limit: int = Query(100, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    user: str | None = Query(None, description="filter by user UPN (case-insensitive)"),
    action: str | None = Query(None, description="filter by action: process|refine|deploy"),
    status: str | None = Query(None, description="filter by status"),
) -> dict:
    rows = audit.read_all()
    if user:
        rows = [r for r in rows if (r.get("user") or "").lower() == user.lower()]
    if action:
        rows = [r for r in rows if (r.get("action") or "").lower() == action.lower()]
    if status:
        rows = [r for r in rows if (r.get("status") or "").lower() == status.lower()]
    rows = list(reversed(rows))  # newest first
    return {
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "runs": rows[offset : offset + limit],
    }


@router.get("/courses", dependencies=[Depends(require_auth)])
def courses() -> dict:
    return {"courses": audit.courses_summary()}


@router.get("/export", dependencies=[Depends(require_auth)])
def export_log() -> Response:
    body = audit.raw_bytes()
    return Response(
        content=body,
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": 'attachment; filename="course-converter-usage.jsonl"',
            "Content-Length": str(len(body)),
        },
    )
