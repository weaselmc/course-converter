# Azure Deployment Workflow

Prereqs: an Azure subscription, an **Azure OpenAI** resource with a `gpt-4o`
deployment, a **Document Intelligence** resource, and (for the LMS writes)
your Canvas course + an API token.

## 0. Decide the secrets model

**Recommended — Managed Identity (zero static secrets):** the Bicep grants the
app's system-assigned identity `Cognitive Services OpenAI User` (on AOAI) and
`Cognitive Services User` (on DI). The code then needs only the endpoints.

**Fallback — API keys in Key Vault:** the same Bicep also creates the Vault
and wires App Service *Key Vault references* for `AOAI-API-KEY` / `DI-API-KEY`.
The app treats empty values as "use Managed Identity", so both modes can coexist.

## 1. Provision

```powershell
az login

# one-time: give the app's identity access (the Bicep does this, but the
# resources must exist first)
$aoai = az cognitiveservices account show -g <aoai-rg> -n <aoai> --query id -o tsv
$di   = az cognitiveservices account show -g <di-rg>   -n <di>   --query id -o tsv

az deployment sub create `
  --location australiasoutheast `
  --template-file infra/main.bicep `
  --parameters environment=prod `
               openaiResourceGroup=<aoai-rg> openaiResourceName=<aoai> `
               diResourceGroup=<di-rg> diResourceName=<di> `
  --output table
```

Or `azd up` (see `azure.yaml`).

## 2. Key Vault (only if using API keys)

```powershell
$kv = az keyvault list --query "[?name=='cv-prod-kv'].id" -o tsv
# Create the secrets BEFORE first start — App Service Key Vault references
# fail app startup if a referenced secret doesn't exist:
az keyvault set-secret --vault-name cv-prod-kv --name AOAI-API-KEY --value ""
az keyvault set-secret --vault-name cv-prod-kv --name DI-API-KEY   --value ""
# Put real values in only if you want key auth; leave "" for Managed Identity.
```

Vault hygiene is set in the Bicep: tenant-only, soft delete (90 d) + purge
protection, no public access. Enable **audit logging** on the Vault (it's on
by default to the platform) and review monthly.

## 3. Build & deploy the app

`make_deploy_zip.py` assembles the flat wwwroot layout App Service
(PYTHON|3.11) expects: `requirements.txt` at the root (App Service pip-installs
it on deploy), an `app.py` entry module, a `startup.sh` startup command, and
both packages flattened to the root (`course_converter_api/`, `processor/`)
plus `prompts/` and `vendor/canvas_import.py`.

```powershell
cd C:\Source\repos\course-converter

# your import script — COPY, never move; and NEVER include.py
Copy-Item ..\auto-canvas\canvas_import.py deployer\vendor\canvas_import.py

# build the deployment zip (dist/cc-app.zip)
python make_deploy_zip.py

$rg = "<rg>"
az webapp deploy --name course-converter-prod -g $rg --src .\dist\cc-app.zip --type zip

# Python 3.11 stack has no FastAPI auto-detection (that's 3.14+), so set the
# startup command explicitly — startup.sh runs:
#   python -m uvicorn app:app --host 0.0.0.0 --port 8000
az webapp config set --name course-converter-prod -g $rg --startup-file "startup.sh"
```

The Bicep already points `CANVAS_IMPORT_SCRIPT` at
`/home/site/wwwroot/vendor/canvas_import.py` and `PROMPT_DIR` at
`/home/site/wwwroot/prompts`, matching this layout.

## 4. Smoke test (from your machine)

```powershell
$base = "https://course-converter-prod.azurewebsites.net"
Invoke-RestMethod "$base/healthz"
Invoke-RestMethod "$base/readyz"     # import_script present?

# DRY-RUN deploy (server env DRY_RUN=1 in a dev instance — never prod):
# builds the exact canvas_import.py command, validates the package, no LMS call.
curl -X POST "$base/api/v1/deploy" `
  -H "X-Canvas-Token: <token>" `
  -F "package=@course-package.zip" `
  -F "course_id=2477"
# → {"job_id": "…", "status": "running"} ; then poll /api/v1/deploy/<job_id>
```

Then a **real** import into the sandbox course (2477) before anything else:
it exercises media upload (two-step presigned flow) and page upsert with your
actual token.

## 5. Post-deploy checklist

- [ ] `readyz` green; `X-Powered-By` absent; HSTS header present (App Service default)
- [ ] Key Vault audit logs flowing; no `SecretGet` from unexpected principals
- [ ] `az keyvault show` → purge protection ON
- [ ] WAF: attach an Azure Front Door / App Gateway WAF policy in front for
      anything user-facing (the Bicep leaves the perimeter to you by default)
- [ ] Entra ID: app registered with a client id for your tooling; user-flow
      limited to your tenant; disable public network access on the KV if all
      callers are App Service (already tenant-scoped)
- [ ] Monitoring: Application Insights linked to the App Service (one `az
      appconfig`-free step: `az monitor app-insights create` + app setting
      `APPINSIGHTS_CONNECTION_STRING`)

## 6. Operating notes

- **Scaling**: horizontal scale-out is safe (stateless); keep one instance
  for small loads — the import subprocess is the only CPU-heavy step and it
 's already concurrent per job.
- **Backups**: nothing to back up (stateless); the source of truth is the
  course content in the LMS + the MD packages you keep in your repos.
- **Rollback**: redeploy the previous zip; the import script is idempotent so
  partial imports from a rolled-forward version converge on re-run.
