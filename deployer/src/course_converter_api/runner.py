"""Runs canvas_import.py as a subprocess — the existing logic, unchanged.

- Token via env (CANVAS_ACCESS_TOKEN), never argv.
- Every output line redacted with the job's token before storage.
- Work dir created per job, removed afterwards (nothing persists).
- DRY_RUN mode for local smoke tests (no LMS contact).
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

from .config import settings
from .jobs import Job
from .security import assert_within, new_job_id, redact, sanitize_filename


def extract_package(archive_bytes: bytes, workdir: Path, max_members: int = 2000) -> Path:
    """Unzip into workdir with traversal + size guards. Returns pages dir."""
    workdir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        if not names:
            raise ValueError("package ZIP is empty")
        if len(names) > max_members:
            raise ValueError(f"too many files in package ({len(names)})")
        for member in names:
            target = workdir / sanitize_filename(member)
            assert_within(workdir, target)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(member) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)

    pages_dir = workdir  # session*.md at the root (processor package layout)
    return pages_dir


def build_command(pages_dir: Path, course_id: int, canvas_url: str, media_folder: str) -> list[str]:
    script = Path(settings.import_script_path)
    return [
        sys.executable,
        str(script),
        "--course-id", str(course_id),
        "--canvas-url", canvas_url,
        "--pages-dir", str(pages_dir),
        "--media-folder", media_folder,
        # note: NO --access-token on argv — it travels in the env below
    ]


def run_import(
    job: Job,
    archive_bytes: bytes,
    course_id: int,
    canvas_url: str,
    media_folder: str,
) -> None:
    from .config import settings as st

    workdir = Path("jobs") / job.id
    job.log(f"workdir: {workdir}")

    try:
        if st.dry_run:
            job.log("DRY_RUN=1 — validating command and package only; not contacting Canvas")
            pages_dir = extract_package(archive_bytes, workdir / "pages").resolve()
            job.log(f"package ok: {sorted(p.name for p in pages_dir.iterdir())}")
            job.detail["files"] = sorted(p.name for p in pages_dir.glob("*.md"))
            job.status = "succeeded"
            job.exit_code = 0
            return

        if not Path(st.import_script_path).is_file():
            job.log(f"ERROR: import script not found at {st.import_script_path} "
                    f"(place canvas_import.py there — see deployer/vendor/README.md)")
            job.status = "failed"
            job.exit_code = 127
            return

        pages_dir = extract_package(archive_bytes, workdir / "pages").resolve()
        md_files = sorted(p.name for p in pages_dir.glob("*.md"))
        job.log(f"package extracted: {len(md_files)} md file(s): {md_files}")

        env = dict(os.environ)
        env["CANVAS_ACCESS_TOKEN"] = job.token or ""
        env.pop("CANVAS_COURSE_ID", None)  # explicit CLI value wins

        cmd = build_command(pages_dir, course_id, canvas_url, media_folder)
        job.log("exec: " + " ".join(c if c != env["CANVAS_ACCESS_TOKEN"] else "[env:CANVAS_ACCESS_TOKEN]" for c in cmd))

        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(pages_dir.parent),
        )
        assert proc.stdout is not None

        def pump() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                if job._cancel.is_set():
                    proc.terminate()
                    break
                job.log(redact(line, job.token))
            proc.wait()

        t = threading.Thread(target=pump, daemon=True)
        t.start()

        while t.is_alive():
            if job._cancel.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                job.status = "cancelled"
                return
            if time.time() - job.created > st.import_timeout_seconds:
                proc.kill()
                job.log("timed out")
                break
            t.join(timeout=1.0)

        rc = proc.returncode
        job.exit_code = rc
        job.status = "succeeded" if rc == 0 else "failed"
        job.log(f"import finished with exit code {rc}")
    except Exception as exc:  # noqa: BLE001 — job boundary: report, don't crash worker
        job.log(f"ERROR: {type(exc).__name__}: {exc}")
        job.status = "failed"
        job.exit_code = -1
    finally:
        job.clear_token()
        shutil.rmtree(workdir, ignore_errors=True)
