"""Build the App Service zip deploy package (flat wwwroot layout).

App Service (PYTHON|3.11) needs, at the zip ROOT:
  - requirements.txt   (auto-installed on deploy)
  - app.py             (entry module for the uvicorn startup command)
  - startup.sh         (startup command file, referenced via
                        `az webapp config set --startup-file startup.sh`)
  - course_converter_api/   (the deployer package, flattened from deployer/src)
  - processor/              (the processor package, flattened from processor/src)
  - prompts/                (conversion prompts)
  - vendor/canvas_import.py (the import script; NEVER include.py)

Usage:  python make_deploy_zip.py
Output: dist/cc-app.zip
"""
from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
WWW = DIST / "wwwroot"

APP_PY = (
    "# App Service entry point (imported by the uvicorn startup command).\n"
    "from course_converter_api.main import app  # noqa: F401\n"
)
STARTUP_SH = "#!/bin/bash\npython -m uvicorn app:app --host 0.0.0.0 --port 8000\n"

REQUIREMENTS = """\
fastapi
uvicorn[standard]
pydantic-settings
python-multipart
requests
markdown
openai
python-docx
python-pptx
azure-ai-documentintelligence
azure-identity
azure-storage-blob
lxml
"""


def build() -> Path:
    if (WWW).exists():
        shutil.rmtree(WWW)
    WWW.mkdir(parents=True)

    # 1. Flatten the two src-layout packages to the root.
    for src, dest in [
        (ROOT / "deployer" / "src" / "course_converter_api", WWW / "course_converter_api"),
        (ROOT / "processor" / "src" / "processor", WWW / "processor"),
    ]:
        if not src.is_dir():
            sys.exit(f"missing package: {src}")
        shutil.copytree(
            src, dest,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info"),
        )

    # 2. Prompts.
    prompts = ROOT / "prompts"
    if not prompts.is_dir():
        sys.exit("missing prompts/ directory")
    shutil.copytree(prompts, WWW / "prompts")

    # 3. Import script — copy, never move, never include.py.
    vendor_src = ROOT / "deployer" / "vendor" / "canvas_import.py"
    if not vendor_src.is_file():
        sys.exit(
            "deployer/vendor/canvas_import.py is missing — copy it from "
            "auto-canvas first (see deployer/vendor/README.md)"
        )
    (WWW / "vendor").mkdir()
    shutil.copy2(vendor_src, WWW / "vendor" / "canvas_import.py")

    # 4. Entry point + requirements at the wwwroot root.
    # NOTE: startup.sh is deliberately NOT in wwwroot/zip — a root startup.sh
    # makes kudu classify the deploy as a static "startup" project (OneDeploy)
    # and skip the Python build. The startup command is set on the site
    # instead: az webapp config set --startup-file dist/startup.sh
    (WWW / "app.py").write_text(APP_PY, newline="\n")
    (DIST / "startup.sh").write_text(STARTUP_SH, newline="\n")
    (WWW / "requirements.txt").write_text(REQUIREMENTS, newline="\n")

    # 5. Zip (entries relative to the wwwroot).
    out = DIST / "cc-app.zip"
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(WWW.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(WWW).as_posix())
    print(f"built {out} ({out.stat().st_size // 1024} KB)")
    print("next:")
    print("  az webapp deploy --name <app> -g <rg> --src " + str(out) + " --type zip")
    print('  az webapp config set --name <app> -g <rg> --startup-file "startup.sh"')
    return out


if __name__ == "__main__":
    build()
