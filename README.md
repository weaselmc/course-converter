# course-converter

Automated replacement for the manual "local AI → Canvas MD → canvas_import.py" workflow.

```
raw docs (PDF/DOCX/PPTX)
        │
        ▼
┌───────────────────────┐        ┌───────────────────────┐
│   PROCESSOR (new)     │  ZIP   │   DEPLOYER (new)      │
│  DI + GPT-4o pipeline │───────▶│  FastAPI wrapper      │
│  plan → convert →     │        │  around your existing │
│  validate → package   │        │  canvas_import.py     │
└───────────────────────┘        └───────────┬───────────┘
                                             │ Canvas API
                                             ▼
                                       learn.tafe.wa.edu.au
```

| Piece | What it is | Status |
|---|---|---|
| `prompts/` | System prompts (plan + per-page conversion) — the "local AI quality" captured as reusable assets | ✅ written |
| `processor/` | Ingest → extract (Document Intelligence / python-docx / python-pptx) → GPT-4o plan → per-page conversion with validation retry → ZIP package | ✅ code, needs Azure keys to run |
| `deployer/` | FastAPI service: `POST /api/v1/deploy` (ZIP + `X-Canvas-Token` header) runs your unmodified `canvas_import.py`; job status + redacted logs | ✅ code, smoke-tested locally |
| `infra/` | Bicep: App Service (Linux), Key Vault, Managed Identity roles for AOAI + DI, optional Storage | ✅ written, needs your AOAI/DI resources |

## Key security properties

- **Canvas token**: header-only, in-memory only, passed to the import script via
  `CANVAS_ACCESS_TOKEN` **environment variable** (never argv, never disk), redacted from
  every log line, overwritten when the job ends.
- **`include.py` is never bundled** — the static-token fallback in canvas_import.py is
  not part of the deployed artifact.
- **Azure AI secrets**: zero by default (Managed Identity); API keys optional in Key Vault.
- **No state on disk**: jobs live in process memory, TTL-cleaned; work dirs deleted after each run.

## Quick start (local)

```powershell
cd C:\Sources\course-converter

# 1. Deployer smoke test (no Azure, no LMS contact)
cd deployer
python -m venv .venv; .venv\Scripts\activate
pip install -e .
$env:DRY_RUN="1"
uvicorn course_converter_api.main:app --port 8000

# 2. Processor (needs Azure OpenAI + DI env vars — see .env.example)
cd ..\processor
pip install -e .
python -m processor.cli --input your-materials\ --output packages\course.zip --dry-plan
python -m processor.cli --input your-materials\ --output packages\course.zip
```

## Docs

- `docs/ARCHITECTURE.md` — system design, data flow, model choice, failure handling
- `docs/API.md` — full endpoint reference + error model
- `docs/DEPLOYMENT.md` — Azure workflow (Key Vault, identities, app settings, smoke test)
- `prompts/system_prompt_page.md` — the conversion system prompt (deliverable #1)
- `deployer/vendor/README.md` — how your canvas_import.py plugs in
