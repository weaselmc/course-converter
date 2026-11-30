# Architecture

## 1. System overview

```
                     ┌────────────────────────────────────────────────────────┐
   User / tooling    │            Azure App Service (Linux, Python 3.11)      │
   ┌──────────┐      │                                                        │
   │ upload   │─────▶│  FastAPI (course_converter_api)                        │
   │ materials│      │  ├── /api/v1/process ──┐                               │
   │  ZIP     │      │  │                     ▼  worker thread                │
   │          │      │  │              ┌──────────────────────────────────┐   │
   │ upload   │      │  │              │ PROCESSOR (same process)        │   │
   │ package  │─────▶│  │              │ ingest → extract → plan →       │   │
   │ + token  │      │  │              │ convert → validate → package    │   │
   └──────────┘      │  │              └───────┬──────────────────────────┘   │
                     │  │                      │                              │
                     │  ├── /api/v1/deploy ────┼──▶ worker thread             │
                     │  │                      ▼                              │
                     │  │              ┌──────────────────────────────────┐   │
                     │  │              │ subprocess: YOUR canvas_import.py│   │
                     │  │              │ (CANVAS_ACCESS_TOKEN via env)    │   │
                     │  │              └──────────────────────────────────┘   │
                     │  │                      │                              │
                     │  └── Job store (in-memory, TTL, redacted log ring)     │
                     └──────────┬───────────────┼────────────────────────────┘
                                │               │
                     ┌──────────▼──────┐ ┌──────▼─────────────────────────┐
                     │ learn.tafe.wa.  │ │ Azure AI                       │
                     │ edu.au (Canvas) │ │ • OpenAI (gpt-4o) — MSI        │
                     └─────────────────┘ │ • Document Intelligence — MSI  │
                                         │ • Key Vault — optional keys    │
                                         └────────────────────────────────┘
```

One service, two capabilities (Processor + Deployer), one job store. Keeping
them in one App Service halves the operational surface; they share the job
model, the redaction utility, and the secrets path. Splitting them into two
services later is a 20-line change (the boundaries are already the routes).

## 2. Processor pipeline

| Stage | Component | Model / library | Why |
|---|---|---|---|
| 1. Ingest | `cli._extract_inputs` | stdlib zip | folder or ZIP of pdf/docx/pptx; nothing stored |
| 2. Extract | `extract.py` | **PDF → Azure AI Document Intelligence** (prebuilt-layout, Markdown out); **DOCX → python-docx**; **PPTX → python-pptx** | DI is the right tool for typeset/scanned PDFs. Word/PowerPoint already carry structure — parsing them deterministically is cheaper and loses less than OCR-style layout extraction. |
| 3. Plan | `convert.plan_course` | **GPT-4o** (`json_object`) | one compact digest of all doc structure → full course JSON (sessions, pages, types, positions, prerequisite chain) |
| 4. Convert | `convert.convert_page` | **GPT-4o**, temperature 0 | one page per call, bounded context (source slice only), system prompt = `prompts/system_prompt_page.md` |
| 5. Validate | `validate.py` | **deterministic, no LLM** | replicates canvas_import.py's exact regexes (module/page/quiz) + house rules (no H1, POINTS == questions, media exists). Failures feed back into the model (max 3 retries). A package that passes here passes the import's structural gates. |
| 6. Package | `package.py` | stdlib zipfile | `session-*.md` (module block + page blocks), `media/*`, `context.json` manifest |

**Why GPT-4o specifically:** 128k context fits whole-session source slices;
strongest instruction-following in the family for a tightly-specified grammar
task; JSON mode for the plan step. Temperature 0 because conversion is
deterministic-feeling — any sampling variance is a defect risk (invented URLs,
grammar drift). If you later add gpt-4.1 to your AOAI resource, only the
`AZURE_OPENAI_DEPLOYMENT` value changes.

**Grounding by construction:** the model only ever sees (a) the system prompt
(facts about the *schema*, not the course), (b) the page spec, and (c) the
assigned source sections. The prompt forbids invented URLs/dates/weights and
mandates `[Placeholder: …]` for gaps — the same honest-gap rule used in the
hand-built pages.

## 3. Deployer

Your `canvas_import.py` is the single source of truth for LMS writes — the
app never reimplements it.

```
POST /api/v1/deploy (multipart: package.zip, course_id; header: X-Canvas-Token)
   → job created (token stored in-memory only)
   → worker: extract ZIP (zip-slip guarded) → subprocess:
        python canvas_import.py --course-id … --canvas-url …
                              --pages-dir … --media-folder …
        env: CANVAS_ACCESS_TOKEN=<job token>      ← not on argv
   → every stdout line → redact(token) → log ring (2000 lines)
   → job done → token overwritten, workdir deleted
```

Properties:

- **Idempotency for free** — canvas_import.py's media reuse (name+size) and
  page update logic already make re-runs safe; the app inherits that.
- **Dry run** — `DRY_RUN=1` validates package + command without touching the
  LMS (used for local smoke tests).
- **Timeout + cancel** — `DELETE` on a running job terminates the subprocess;
  `import_timeout_seconds` (default 30 min) kills hung imports.
- **No persistence by design** — App Service is stateless; jobs survive only
  while the instance lives. Optional Storage Account (in the Bicep) can be
  wired in for audit logs if compliance requires it.

## 4. Token lifecycle (the sensitive part)

```
client ──X-Canvas-Token──▶ FastAPI (memory: Job.token)
                              │  (never: body, URL, argv, disk, logs)
                              ▼
                    subprocess env CANVAS_ACCESS_TOKEN
                              │
                    canvas_import.py → Canvas API
                              ▼
                    job finished → Job.token = None; workdir deleted
```

- Accepted **only** from the header (a body field would be loggable in
  multipart dumps — the header isn't in the request body).
- `security.redact()` scrubs the exact token (and its %-encoded form) from
  every log line before storage, so even a chatty dependency can't leak it.
- `include.py` is deliberately **not** deployed; the script's static-token
  fallback has no file to fall back to in production.

## 5. Failure handling

| Failure | Behaviour |
|---|---|
| Missing Azure keys | `/readyz` shows degraded; process jobs fail fast with a clear message; deploy jobs unaffected |
| LLM output fails validation | issue list fed back to the model, up to 3 retries; then job fails with the full issue list |
| Package fails final validation | **no ZIP emitted** — never ship a package the import will reject |
| canvas_import.py non-zero exit | job `failed`, exit code + redacted logs available |
| App instance restarts mid-job | job gone (404) — by design; verify state in the LMS instead |
| Bad ZIP (zip-slip, empty, oversized) | 422 before any job is created |

## 6. What is NOT automated (and why)

- **Course judgement calls** (what counts as a session, assessment design):
  the planner proposes from source material and marks gaps; a human reviews
  the plan (`--dry-plan`) before pages are generated. This keeps the honest-
  gap rule intact — the pipeline is fast, not omniscient.
- **Deleting live content**: canvas_import.py is create/update; nothing here
  deletes course content without a separate, explicit tool.
