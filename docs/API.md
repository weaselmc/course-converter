# API Design — course-converter Deployer

Base path: `https://<app>.azurewebsites.net` · OpenAPI docs at `/docs` (disable on prod if you prefer: `FastAPI(docs_url=None)`).

Authentication: **Entra ID (Azure AD)** app-service authentication is the intended perimeter (single-tenant, your staff + any service principal you issue). The Canvas token is a **per-request credential**, not an app secret — it travels in the `X-Canvas-Token` header on the deploy call and lives only for that job.

---

## Deploy (wrap canvas_import.py)

### `POST /api/v1/deploy` → `202`

Trigger an import of a course package.

**Multipart form fields**

| Field | Type | Required | Notes |
|---|---|---|---|
| `package` | file | yes | ZIP from the Processor (or hand-built): `session*.md` / `welcome*.md`, `media/*`, `context.json` |
| `course_id` | int | yes* | Canvas course ID (*or the server default `CANVAS_DEFAULT_COURSE_ID`) |
| `canvas_url` | string | no | default `https://learn.tafe.wa.edu.au` |
| `media_folder` | string | no | course files folder for media, default `Course Images` |

**Headers**

| Header | Required | Notes |
|---|---|---|
| `X-Canvas-Token` | yes | Canvas API access token. **Header-only by design** — it is never accepted in the body, stored, or logged. Minimum length 16. |

**202 response**

```json
{ "job_id": "job-9f3c2ab1d04e5f60", "status": "running" }
```

**Errors:** `401` missing/short token · `413` over upload limit · `422` empty package / no course_id

### `GET /api/v1/deploy/{job_id}?logs=200`

```json
{
  "id": "job-…", "kind": "deploy", "status": "succeeded",
  "exit_code": 0,
  "detail": { "course_id": 2477, "canvas_url": "https://learn.tafe.wa.edu.au",
              "media_folder": "Course Images", "package_bytes": 48213 },
  "logs": ["workdir: jobs/job-…", "package ok: […]", "Processing session-1.md", …]
}
```

Statuses: `queued → running → succeeded | failed | cancelling → cancelled`.
Logs are the import script's stdout/stderr with the token redacted; ring-buffered (2000 lines, last N via `?logs=`).

### `DELETE /api/v1/deploy/{job_id}` → `200 / 409`

Cancel a queued/running import (terminates the subprocess; Canvas-side work
already committed stays committed — canvas_import.py is idempotent, so a
re-run converges).

---

## Process (raw materials → package)

### `POST /api/v1/process` → `202`

| Form field | Required | Notes |
|---|---|---|
| `materials` | yes | ZIP of `.pdf`/`.docx`/`.pptx` |
| `course_hint` | no | e.g. `"PPT Perform Physical and Mechanical Tests, 20 x 5h, start position 2"` — steers the planner |

Runs: extract → plan → convert (with validation retry) → validate → package.
Requires Azure OpenAI + (for PDFs) Document Intelligence to be configured.

### `GET /api/v1/process/{job_id}`

Status + full log (conversion attempts, validation issues, retries).

### `GET /api/v1/process/{job_id}/package` → `application/zip`

The finished package (MD + media + context.json) — feed it straight into
`POST /api/v1/deploy`. `409` until the job succeeds.

---

## Health

| Endpoint | Meaning |
|---|---|
| `GET /healthz` | liveness (always 200 while the process runs) |
| `GET /readyz` | `import_script` present? `dry_run`? active job count — 200 with `status: degraded` if the import script is missing |

---

## Error model (all endpoints)

| Code | When |
|---|---|
| `401` | token missing/too short |
| `404` | job unknown or expired (TTL elapsed) |
| `409` | state conflict (cancel of finished job, package not ready) |
| `413` | upload over `MAX_UPLOAD_MB` |
| `422` | malformed request (empty upload, no course id) |
| `500` | unexpected — job logs carry the redacted traceback |

## Conventions

- No pagination needed: responses are single-job.
- Job ids: `job-<16 hex>` (server-generated, unguessable).
- Timeouts: imports hard-stop at `import_timeout_seconds` (default 1800 s).
- Everything stateless: safe to scale out horizontally (jobs are per-instance;
  don't load-balance a follow-up GET to a different instance — or add the
  optional Storage-backed job store if you need that guarantee).
