"""Canvas course downloader — pulls a course from Canvas and converts to MD.

Mirrors auto-canvas/canvas_export.py (markdownify + Canvas API) but returns
the module .md files in-memory instead of writing to disk, so the API can
serve them directly to the Adjust-existing panel.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class ModuleMd:
    filename: str
    markdown: str
    page_count: int


@dataclass
class DownloadResult:
    course_name: str
    course_code: str
    modules: list[ModuleMd] = field(default_factory=list)
    total_pages: int = 0


def _safe_name(name: str) -> str:
    return re.sub(r"[^\w\-]", "-", name).strip("-") or "module"


def download_course(canvas_url: str, course_id: str, token: str) -> DownloadResult:
    """Download all modules of a Canvas course and convert pages to MD.

    Uses the same API calls as auto-canvas/canvas_export.py:
      GET /api/v1/courses/{id}/modules?per_page=100
      GET /api/v1/courses/{id}/modules/{mid}/items?per_page=100
      GET /api/v1/courses/{id}/pages/{page_url}
      GET /api/v1/courses/{id}/assignments?per_page=100

    HTML → MD via markdownify (same as canvas_export.py).
    """
    import requests
    from markdownify import markdownify as _md

    base = canvas_url.rstrip("/")
    headers = {"Authorization": f"Bearer {token}"}
    api = f"{base}/api/v1"

    result = DownloadResult(course_name="", course_code="")

    # 1. Course info
    r = requests.get(f"{api}/courses/{course_id}", headers=headers, timeout=30)
    r.raise_for_status()
    c = r.json()
    result.course_name = c.get("name", "")
    result.course_code = c.get("course_code", "")

    # 2. Assignments (for PAGE_TYPE: ASSIGNMENT enrichment)
    assignments: dict[int, dict] = {}
    try:
        ar = requests.get(f"{api}/courses/{course_id}/assignments?per_page=100",
                          headers=headers, timeout=30)
        if ar.status_code == 200:
            for a in ar.json():
                assignments[a["id"]] = a
    except Exception:
        pass

    # 3. Modules (position order)
    mr = requests.get(f"{api}/courses/{course_id}/modules?per_page=100",
                      headers=headers, timeout=30)
    mr.raise_for_status()
    modules = sorted(mr.json(), key=lambda m: m.get("position", 0))

    for mod in modules:
        mod_name = mod.get("name", "")
        mod_id = mod.get("id")
        lines: list[str] = [
            "<!-- CANVAS_MODULE_START -->",
            f"MODULE_TITLE: {mod_name}",
            f"MODULE_POSITION: {mod.get('position', 0)}",
            "<!-- CANVAS_MODULE_END -->",
            "",
        ]
        page_order = 1
        page_count = 0

        # 4. Module items (position order)
        try:
            ir = requests.get(
                f"{api}/courses/{course_id}/modules/{mod_id}/items?per_page=100",
                headers=headers, timeout=30)
            ir.raise_for_status()
            items = sorted(ir.json(), key=lambda i: i.get("position", 0))
        except Exception:
            continue  # skip module if items fail

        for item in items:
            itype = item.get("type", "")

            if itype == "Page":
                page_url = item.get("page_url", "")
                try:
                    pr = requests.get(f"{api}/courses/{course_id}/pages/{page_url}",
                                      headers=headers, timeout=30)
                    pr.raise_for_status()
                    pd = pr.json()
                    md_content = _md(pd.get("body", ""))
                except Exception:
                    continue

                title = pd.get("title", "")
                lines += [
                    "<!-- CANVAS_PAGE_START -->",
                    f"PAGE_TITLE: {title}",
                    f"PAGE_SLUG: {page_url}",
                    "PAGE_TYPE: MODULE",
                    f"PAGE_ORDER: {page_order}",
                    "<!-- CANVAS_PAGE_END -->",
                    "",
                    md_content,
                    "",
                ]
                page_order += 1
                page_count += 1

            elif itype == "Assignment":
                aid = item.get("id")
                a = assignments.get(aid, {})
                title = item.get("title", a.get("title", f"Assignment {aid}"))
                desc = a.get("description", "")
                lines += [
                    "<!-- CANVAS_PAGE_START -->",
                    f"PAGE_TITLE: {title}",
                    f"PAGE_SLUG: assignment-{aid}",
                    "PAGE_TYPE: ASSIGNMENT",
                    f"PAGE_ORDER: {page_order}",
                    "<!-- CANVAS_PAGE_END -->",
                    "",
                    f"## {title}",
                    "",
                    _md(desc) if desc else "*No description.*",
                    "",
                ]
                page_order += 1
                page_count += 1

            elif itype == "Quiz":
                title = item.get("title", f"Quiz {item.get('id')}")
                lines += [
                    "<!-- CANVAS_PAGE_START -->",
                    f"PAGE_TITLE: {title}",
                    f"PAGE_SLUG: quiz-{item.get('id')}",
                    "PAGE_TYPE: QUIZ",
                    f"PAGE_ORDER: {page_order}",
                    "<!-- CANVAS_PAGE_END -->",
                    "",
                    f"## {title}",
                    "",
                    "*Quiz content exported as placeholder — download questions via Canvas UI.*",
                    "",
                ]
                page_order += 1
                page_count += 1

            elif itype == "ExternalUrl":
                title = item.get("title", "External link")
                url = item.get("external_url", "")
                lines += [
                    "<!-- CANVAS_PAGE_START -->",
                    f"PAGE_TITLE: {title}",
                    f"PAGE_SLUG: ext-{item.get('id')}",
                    "PAGE_TYPE: MODULE",
                    f"PAGE_ORDER: {page_order}",
                    "<!-- CANVAS_PAGE_END -->",
                    "",
                    f"**{title}**: {url}",
                    "",
                ]
                page_order += 1
                page_count += 1

            elif itype == "File":
                title = item.get("title", "File")
                lines += [
                    "<!-- CANVAS_PAGE_START -->",
                    f"PAGE_TITLE: {title}",
                    f"PAGE_SLUG: file-{item.get('id')}",
                    "PAGE_TYPE: MODULE",
                    f"PAGE_ORDER: {page_order}",
                    "<!-- CANVAS_PAGE_END -->",
                    "",
                    f"**File**: {title}",
                    "",
                ]
                page_order += 1
                page_count += 1

        if page_count == 0:
            continue  # skip empty modules

        filename = f"session-{mod.get('position', 0)}-{_safe_name(mod_name)}.md"
        result.modules.append(ModuleMd(
            filename=filename,
            markdown="\n".join(lines),
            page_count=page_count,
        ))
        result.total_pages += page_count

    return result
