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
