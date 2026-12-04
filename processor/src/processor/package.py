"""Stage 6 — package: MD files + media/ + context.json into a ZIP.

The ZIP layout matches canvas_import.py's expectations:
  <package>.zip
  ├── session-1.md, session-2.md, ...   (discovered by name prefix)
  ├── welcome.md                        (optional, if the course keeps one)
  ├── media/<files>                     (images referenced as media/<name>)
  └── context.json                      (manifest/audit trail — the import
                                         ignores it, it is for you)
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .config import settings
from .models import CoursePlan, ImageRef, SessionSpec, SourceDoc


def _module_block(s: SessionSpec) -> str:
    lines = [
        "<!-- CANVAS_MODULE_START -->",
        f"MODULE_TITLE: {s.title}",
        f"MODULE_CODE: {s.code}",
        f"MODULE_POSITION: {s.position}",
    ]
    if s.assignment_group:
        lines.append(f"ASSIGNMENT_GROUP: {s.assignment_group}")
    if s.duration:
        lines.append(f"MODULE_DURATION: {s.duration}")
    if s.prerequisite:
        lines.append(f"PREREQUISITE: {s.prerequisite}")
    lines.append("<!-- CANVAS_MODULE_END -->")
    return "\n".join(lines)


def build_package(
    plan: CoursePlan,
    pages_by_file: dict[str, list[str]],   # filename -> [md blocks in order]
    media: list[ImageRef],
    out_path: str | Path,
    report_dict: dict,
    extra_files: dict[str, str] | None = None,   # filename -> markdown text
    extra_media: dict[str, bytes] | None = None, # name -> bytes
) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    buf = io.BytesIO()
    # Deterministic cleanup of every page block so the packaged output is always
    # student-ready (strip lecturer instructions, Blackboard→Canvas, placeholders),
    # regardless of what the LLM emitted.
    from .postprocess import clean_md
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for s in plan.sessions:
            blocks = pages_by_file.get(s.file)
            if blocks is None:
                raise RuntimeError(f"no converted pages for {s.file}")
            text = _module_block(s) + "\n\n" + "\n\n".join(clean_md(b) for b in blocks)
            z.writestr(s.file, text)

        # Deterministic extra files (e.g. the Welcome module).
        for fname, ftext in (extra_files or {}).items():
            z.writestr(fname, ftext)

        # de-dup media by suggested_name (first wins)
        seen: set[str] = set()
        for img in media:
            if img.suggested_name in seen:
                continue
            seen.add(img.suggested_name)
            z.writestr(f"media/{img.suggested_name}", img.blob)
        # Extra media (e.g. the LAP document, static Welcome images, staff photo).
        for name, blob in (extra_media or {}).items():
            if name in seen:
                continue
            seen.add(name)
            z.writestr(f"media/{name}", blob)

        context = {
            "format": "course-converter/package",
            "version": __version__,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "model": settings.openai_deployment,
            "pipeline": "course-converter processor",
            "course": {
                "title": plan.course_title,
                "code": plan.course_code,
                "cluster": plan.cluster,
                "start_position": plan.start_position,
            },
            "sessions": [
                {
                    "file": s.file,
                    "title": s.title,
                    "code": s.code,
                    "position": s.position,
                    "prerequisite": s.prerequisite,
                    "pages": [p.title for p in s.pages],
                }
                for s in plan.sessions
            ],
            "media": sorted(seen),
            "report": report_dict,
        }
        z.writestr("context.json", json.dumps(context, indent=2))

    out_path.write_bytes(buf.getvalue())
    return out_path
