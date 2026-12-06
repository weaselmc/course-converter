"""In-memory job store (stateless service — jobs die with the process by design).

Deliberate trade-off: the service keeps NO state on disk. A running import
is tracked in memory; once it finishes, results + redacted logs are
available for JOB_TTL_SECONDS, then everything (including the Canvas
token) is dropped. If the App Service instance restarts mid-import, the
job is gone — clients should treat a 404 on a running job as
"check your LMS", not as failure. For audit-grade persistence, add the
optional Storage Account (see infra/) and write the redacted log there.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Literal

JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelling", "cancelled"]


@dataclass
class Job:
    id: str
    kind: Literal["deploy", "process"]
    status: JobStatus = "queued"
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    token: str | None = None                 # in-memory only; cleared on finish
    detail: dict[str, Any] = field(default_factory=dict)
    logs: deque[str] = field(default_factory=lambda: deque(maxlen=2000))
    exit_code: int | None = None
    package_name: str | None = None          # downloadable result, if any
    _package_bytes: bytes | None = field(default=None, repr=False)
    _cancel: threading.Event = field(default_factory=threading.Event)
    owner: str = ""                          # signed-in email; jobs are private per user

    def log(self, line: str) -> None:
        self.logs.append(line.rstrip())
        self.updated = time.time()

    def clear_token(self) -> None:
        self.token = None

    def snapshot(self, include_logs: bool = False, log_tail: int = 200) -> dict:
        d = {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "created": self.created,
            "updated": self.updated,
            "exit_code": self.exit_code,
            "detail": self.detail,
            "owner": self.owner,
            "package_available": self._package_bytes is not None,
        }
        if include_logs:
            d["logs"] = list(self.logs)[-log_tail:]
        return d


class JobStore:
    def __init__(self, ttl_seconds: int = 3600) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self.ttl = ttl_seconds

    def add(self, job: Job) -> Job:
        with self._lock:
            self._prune()
            self._jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            j = self._jobs.get(job_id)
            if j and self._expired(j):
                del self._jobs[job_id]
                return None
            return j

    def request_cancel(self, job_id: str) -> bool:
        with self._lock:
            j = self._jobs.get(job_id)
            if j and j.status in ("queued", "running"):
                j._cancel.set()
                return True
        return False

    def _expired(self, j: Job) -> bool:
        return (
            j.status in ("succeeded", "failed", "cancelled")
            and time.time() - j.updated > self.ttl
        )

    def _prune(self) -> None:
        for k in [k for k, v in self._jobs.items() if self._expired(v)]:
            del self._jobs[k]


store = JobStore()


# ── On-disk job artifacts (survive the in-memory TTL / app sleep) ─────────────
# _run_process writes each job's generated package + analysis archive under
# jobs/<id>/ (package.zip, archive.zip, meta.json) and does NOT delete them —
# only the scratch `work/` dir and temp materials are cleaned. Those files
# outlive the in-memory Job (evicted after JOB_TTL_SECONDS / on app sleep), so
# the download + history routes fall back to them. The root is env-configurable
# (CC_JOBS_DIR) so the App Service can point it at a durable location.
from pathlib import Path as _JobPath


def jobs_root() -> _JobPath:
    import os
    root = os.environ.get("CC_JOBS_DIR") or "jobs"
    p = _JobPath(root)
    p.mkdir(parents=True, exist_ok=True)
    return p


def job_dir(job_id: str) -> _JobPath:
    from .security import sanitize_filename
    safe = sanitize_filename(job_id or "")
    if not safe or safe in (".", ".."):
        raise ValueError(f"bad job id: {job_id!r}")
    return jobs_root() / safe


def disk_job_meta(job_id: str) -> dict | None:
    """Read jobs/<id>/meta.json (written on job finish). None if absent."""
    import json
    try:
        p = job_dir(job_id) / "meta.json"
        if not p.is_file():
            return None
        meta = json.loads(p.read_text(encoding="utf-8"))
        meta["job_id"] = job_id
        meta.setdefault("id", job_id)
        meta["source"] = "disk"
        return meta
    except Exception:
        return None


def disk_package_bytes(job_id: str) -> bytes | None:
    """Read jobs/<id>/package.zip from disk. None if absent."""
    try:
        p = job_dir(job_id) / "package.zip"
        return p.read_bytes() if p.is_file() else None
    except Exception:
        return None


def disk_list_jobs() -> list[dict]:
    """Jobs found on disk (those with a meta.json), newest first. Used to
    extend the in-memory history with finished jobs the store has evicted."""
    import json
    out: list[dict] = []
    try:
        for d in jobs_root().iterdir():
            if not d.is_dir():
                continue
            meta_path = d / "meta.json"
            if not meta_path.is_file():
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {"id": d.name, "job_id": d.name, "source": "disk"}
            meta.setdefault("id", d.name)
            meta["job_id"] = d.name
            meta["source"] = "disk"
            meta["package_available"] = (d / "package.zip").is_file()
            out.append(meta)
    except Exception:
        return out
    out.sort(key=lambda m: m.get("created") or 0, reverse=True)
    return out
