"""Security primitives: token handling and log redaction.

Rules implemented here:
- The Canvas token enters ONLY via the `X-Canvas-Token` header.
- It is held in the in-memory job store and passed to the import
  subprocess via the CANVAS_ACCESS_TOKEN environment variable — never on
  the command line (visible in process listings) and never in a URL.
- Every log line is passed through redact(token) before storage, so the
  exact token string can never appear in logs, even if the import script
  or a dependency prints it.
- The token is dropped (overwritten) as soon as the job ends.
- include.py is never bundled — the script's token fallback is disabled
  by not shipping that file; the env var is the only token source.
"""
from __future__ import annotations

import re
import secrets
import unicodedata
from pathlib import Path

TOKEN_HEADER = "X-Canvas-Token"


def token_from_header(value: str | None) -> str:
    if not value or not value.strip():
        raise ValueError("missing X-Canvas-Token header")
    token = value.strip()
    if len(token) < 16:
        raise ValueError("token looks too short to be a Canvas API token")
    return token


def redact(line: str, token: str | None) -> str:
    """Replace the exact token (and URL-encoded forms) with [REDACTED]."""
    if not token:
        return line
    out = line.replace(token, "[REDACTED]")
    # canvas tokens are URL-safe-ish but guard against %-encoding leaks
    try:
        import urllib.parse

        pct = urllib.parse.quote(token, safe="")
        if pct != token:
            out = out.replace(pct, "[REDACTED]")
    except Exception:
        pass
    return out


def sanitize_filename(name: str) -> str:
    """Zip-slip / traversal guard for extracted members."""
    name = unicodedata.normalize("NFKC", name or "")
    name = Path(name).name          # strip any directory part
    name = re.sub(r"[^\w.\-]", "_", name)
    if name in ("", ".", ".."):
        raise ValueError("unsafe file name")
    return name


def new_job_id() -> str:
    return f"job-{secrets.token_hex(8)}"


def assert_within(base: Path, target: Path) -> None:
    base_r = base.resolve()
    target_r = target.resolve()
    if not str(target_r).startswith(str(base_r)):
        raise ValueError(f"path escapes working directory: {target.name}")
