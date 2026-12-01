"""Usage + course tracking — append-only JSONL on app disk.

One line per completed job (process / refine / deploy):
    {"ts": "...", "user": "upn", "action": "process", "course": "...",
     "files": [...], "status": "succeeded", "duration_ms": 4200,
     "bytes_in": 12345, "job_id": "job-...", "detail": {...}}

Design notes:
- App Service local disk is EPHEMERAL (wiped on redeploy/scale events).
  This is deliberate for now (dev-grade, zero cost); the log is exportable
  any time via GET /api/v1/audit/export, and the writer is a small class so
  a persistent backend (Storage account) can be swapped in later.
- Thread-safe: every append takes a lock; readers read the whole file
  (bounded: one line per job; thousands of lines is still small).
- The Canvas token and any secrets are NEVER written here — only the
  redacted fields chosen by the caller.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import settings

_LOCK = threading.Lock()


def _path() -> Path:
    p = Path(settings.audit_path)
    return p


def record(
    user: str,
    action: str,
    course: str = "",
    files: list[str] | None = None,
    status: str = "",
    duration_ms: int | None = None,
    bytes_in: int | None = None,
    job_id: str = "",
    detail: dict[str, Any] | None = None,
) -> dict:
    """Append one audit line; returns the record (also useful for tests)."""
    rec = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "user": user,
        "action": action,
        "course": course,
        "files": files or [],
        "status": status,
        "duration_ms": duration_ms,
        "bytes_in": bytes_in,
        "job_id": job_id,
        "detail": detail or {},
    }
    line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
    with _LOCK:
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    return rec


def read_all() -> list[dict]:
    with _LOCK:
        p = _path()
        if not p.is_file():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # partial write; skip
        return out


def courses_summary() -> list[dict]:
    """Aggregate distinct courses: run count, last used, users."""
    rows: dict[str, dict] = {}
    for rec in read_all():
        course = (rec.get("course") or "").strip() or "(untitled)"
        row = rows.setdefault(
            course,
            {"course": course, "runs": 0, "succeeded": 0, "failed": 0,
             "last_used": rec.get("ts", ""), "users": []},
        )
        row["runs"] += 1
        if rec.get("status") == "succeeded":
            row["succeeded"] += 1
        else:
            row["failed"] += 1
        if rec.get("ts", "") >= row["last_used"]:
            row["last_used"] = rec.get("ts", "")
        u = rec.get("user") or ""
        if u and u not in row["users"]:
            row["users"].append(u)
    return sorted(rows.values(), key=lambda r: r["last_used"], reverse=True)


def raw_bytes() -> bytes:
    with _LOCK:
        p = _path()
        if not p.is_file():
            return b""
        return p.read_bytes()


def now_ms() -> int:
    return int(time.time() * 1000)
