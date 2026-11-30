"""FastAPI application entry point.

Run locally:
    uvicorn course_converter_api.main:app --port 8000

On Azure App Service the start command is:
    uvicorn course_converter_api.main:app --host 0.0.0.0 --port $PORT
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .routes import deployment, health, processing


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

# Keep CORS off by default; this is an API for your tooling, not the web.
# If a browser UI is added later, scope CORSMiddleware to the exact origin.

app.include_router(health.router)
app.include_router(deployment.router)
app.include_router(processing.router)


@app.get("/", include_in_schema=False)
def root() -> dict:
    return {"service": "course-converter", "docs": "/docs", "health": "/healthz"}
