# vendor/ — where canvas_import.py lives at runtime

The Deployer runs **your existing `canvas_import.py` unmodified** as a
subprocess. At deploy time, copy it here:

```
# auto-canvas is a sibling under C:\Source\repos
cp ..\..\..\auto-canvas\canvas_import.py \
   deployer\vendor\canvas_import.py
```

(or set `CANVAS_IMPORT_SCRIPT` to wherever it is).

## Security rules for this folder

1. **Never copy `include.py` here.** It contains a live Canvas token. The
   app passes the per-request token via the `CANVAS_ACCESS_TOKEN`
   environment variable, so the script's `include.py` fallback is never
   needed — and if `include.py` is absent, that fallback path is dead
   weight that could leak a static token into a deployed artifact.
2. The token is passed **in the environment, not on the command line** —
   it never appears in process listings.
3. This directory is in `.gitignore` territory by convention: treat any
   copied script as reviewable code, but keep the real one in its repo
   as the source of truth.

## Runtime expectations of canvas_import.py (what the app relies on)

- CLI: `--course-id`, `--canvas-url`, `--pages-dir`, `--media-folder`
- Token: `CANVAS_ACCESS_TOKEN` env var (or `--access-token`)
- Pages dir: `session*.md` / `welcome*.md` / `assessments*.md` + `media/`
- Exit code 0 = success; stdout/stderr = logs (token-redacted by the app)
