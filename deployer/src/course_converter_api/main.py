"""FastAPI application entry point.

Run locally:
    uvicorn course_converter_api.main:app --port 8000

On Azure App Service the start command is:
    uvicorn course_converter_api.main:app --host 0.0.0.0 --port $PORT
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
import logging

log = logging.getLogger("cc.main")

from . import __version__
from .routes import admin, audit_routes, auth_routes, canvas, deployment, health, jobs, login, processing, refine


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Nothing to warm up; Azure OpenAI/DI clients are created per call.
    yield
    # Process exit drops all in-memory jobs (and any live tokens) by design.


app = FastAPI(
    title="course-converter Deployer",
    version=__version__,
    description=(
        "Wraps canvas_import.py for the TAFE LMS. Upload a course package "
        "(MD + media + context.json) and a Canvas token (X-Canvas-Token "
        "header) to import modules. Tokens are in-memory only and are "
        "redacted from all logs."
    ),
    lifespan=lifespan,
)

# Keep CORS off by default; the UI is same-origin (served from this app).

app.include_router(health.router)
app.include_router(login.router)
app.include_router(auth_routes.router)
app.include_router(processing.router)
app.include_router(jobs.router)
app.include_router(refine.router)
app.include_router(canvas.router)
app.include_router(deployment.router)
app.include_router(audit_routes.router)
app.include_router(admin.router)


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return a JSON error (not the default HTML 500) + log the full traceback,
    so the UI can show a useful message and the App Service log has the cause."""
    import traceback as _tb
    log.error("unhandled error on %s %s: %s: %s\n%s",
              request.method, request.url.path, type(exc).__name__, exc,
              "".join(_tb.format_exception(type(exc), exc, exc.__traceback__)))
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal error: {type(exc).__name__}: {exc}"},
    )


def _static_dir() -> Path | None:
    d = Path(__file__).parent / "static"
    return d if d.is_dir() else None


# Serve the web UI (same-origin, so no CORS needed).
_sdir = _static_dir()
if _sdir is not None:
    app.mount(
        "/",
        StaticFiles(directory=str(_sdir), html=True),
        name="ui",
    )
else:  # pragma: no cover — dev fallback
    @app.get("/", include_in_schema=False)
    def root() -> dict:
        return {
            "service": "course-converter",
            "docs": "/docs",
            "health": "/healthz",
            "note": "static UI not bundled; see deployer/static/",
        }


@app.get("/debug/netprobe", include_in_schema=False)
def netprobe() -> dict:
    """Diagnostic: DNS / TCP / HTTP / OpenAI call from inside the container.

    Dev-only; remove before any production exposure.
    """
    import os
    import socket
    import time
    import urllib.request

    from processor.config import settings

    out: dict = {
        "openai_endpoint": settings.openai_endpoint,
        "di_endpoint": settings.di_endpoint,
        "openai_api_key_set": bool(settings.openai_api_key),
        "openai_api_key_fingerprint": (settings.openai_api_key[:8] + f"...len={len(settings.openai_api_key)}") if settings.openai_api_key else "EMPTY",
        "di_api_key_fingerprint": (settings.di_api_key[:8] + f"...len={len(settings.di_api_key)}") if settings.di_api_key else "EMPTY",
        "env_openai_key": (os.environ.get("AZURE_OPENAI_API_KEY") or "EMPTY")[:8],
    }
    host = settings.openai_endpoint.replace("https://", "").replace("http://", "").rstrip("/").split("/")[0]

    # 1. DNS
    t0 = time.time()
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
        out["dns"] = {"ok": True, "ips": sorted({i[4][0] for i in infos}), "ms": int((time.time() - t0) * 1000)}
    except Exception as exc:  # noqa: BLE001
        out["dns"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "ms": int((time.time() - t0) * 1000)}

    # 2. TCP connect
    t0 = time.time()
    try:
        sock = socket.create_connection((host, 443), timeout=8)
        sock.close()
        out["tcp"] = {"ok": True, "ms": int((time.time() - t0) * 1000)}
    except Exception as exc:  # noqa: BLE001
        out["tcp"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "ms": int((time.time() - t0) * 1000)}

    # 3. Plain HTTPS GET (auth check)
    t0 = time.time()
    try:
        req = urllib.request.Request(
            f"{settings.openai_endpoint.rstrip('/')}/openai/deployments/{settings.openai_deployment}?api-version={settings.openai_api_version}",
            method="GET",
            headers={"api-key": settings.openai_api_key or ""},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                out["https"] = {"ok": True, "status": resp.status, "ms": int((time.time() - t0) * 1000)}
        except urllib.error.HTTPError as he:
            out["https"] = {"ok": True, "status": he.code, "note": "reached server (HTTP error expected for GET)", "ms": int((time.time() - t0) * 1000)}
    except Exception as exc:  # noqa: BLE001
        out["https"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "ms": int((time.time() - t0) * 1000)}

    # 4. Real OpenAI call through the same client the jobs use
    t0 = time.time()
    try:
        from processor.convert import _client

        client = _client()
        resp = client.chat.completions.create(
            model=settings.openai_deployment,
            messages=[{"role": "user", "content": "Say OK"}],
            max_tokens=5,
        )
        out["openai_call"] = {
            "ok": True,
            "text": (resp.choices[0].message.content or "")[:40],
            "ms": int((time.time() - t0) * 1000),
        }
    except Exception as exc:  # noqa: BLE001
        out["openai_call"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "ms": int((time.time() - t0) * 1000)}

    # 5. BIG call — mimics a real conversion page (long prompt, ~1.5k output tokens)
    if os.environ.get("NETPROBE_BIG", "1") == "1":
        t0 = time.time()
        try:
            from processor.convert import _client

            client = _client()
            resp = client.chat.completions.create(
                model=settings.openai_deployment,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            "You are converting a VET course document into Canvas-ready Markdown. "
                            "Write a complete 500-word lesson section on water chemistry for a "
                            "Certificate IV lab techniques course, with an objectives list, three "
                            "short paragraphs, a discussion activity, and a 4-question knowledge check. "
                            "Use H2 headings only."
                        ),
                    }
                ],
                max_tokens=1500,
            )
            out["big_call"] = {
                "ok": True,
                "tokens": resp.usage.completion_tokens if resp.usage else None,
                "ms": int((time.time() - t0) * 1000),
            }
        except Exception as exc:  # noqa: BLE001
            out["big_call"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "ms": int((time.time() - t0) * 1000)}

    return out
