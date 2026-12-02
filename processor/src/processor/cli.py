"""Processor CLI — end-to-end pipeline.

    python -m processor.cli --input materials/ --output packages/course.zip \
        [--course-hint "PPT Perform Physical and Mechanical Tests, 20 x 5h"] \
        [--dry-plan]

Stages: ingest -> extract -> plan -> convert (with validation retry)
        -> validate package -> package ZIP (MD + media + context.json).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .config import settings
from .models import PipelineReport, SourceDoc


def _extract_inputs(path: str | Path) -> list[SourceDoc]:
    """PDF/DOC/DOCX/PPT/PPTX/XLS/XLSX files, or a ZIP of them."""
    from .extract import ingest

    ALLOWED = (".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx")
    p = Path(path)
    if p.is_dir():
        files = sorted(
            f for f in p.iterdir()
            if f.suffix.lower() in ALLOWED
        )
    elif p.suffix.lower() == ".zip":
        import zipfile

        tmp = p.parent / f".extract-{p.stem}"
        tmp.mkdir(exist_ok=True)
        with zipfile.ZipFile(p) as z:
            names = [n for n in z.namelist() if n.lower().endswith(ALLOWED)]
            if not names:
                raise ValueError("no supported files inside the ZIP (pdf/doc/docx/ppt/pptx/xls/xlsx)")
            z.extractall(tmp)
            files = sorted({
                *tmp.glob("**/*.pdf"), *tmp.glob("**/*.doc"), *tmp.glob("**/*.docx"),
                *tmp.glob("**/*.ppt"), *tmp.glob("**/*.pptx"), *tmp.glob("**/*.xls"), *tmp.glob("**/*.xlsx"),
            })
    else:
        files = [p]
    if not files:
        raise ValueError("no input documents found (pdf/doc/docx/ppt/pptx/xls/xlsx)")
    return ingest([str(f) for f in files])


def _fetch_url_content(urls: list[str], max_chars: int = 12000) -> str:
    """Fetch each URL and extract readable text. Returns a combined digest."""
    import re as _re
    import urllib.request

    parts: list[str] = []
    for url in urls[:6]:  # cap at 6 URLs to keep the prompt manageable
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (course-converter)"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read(200_000).decode("utf-8", "replace")
            # Strip HTML tags (crude but effective)
            text = _re.sub(r"<script[^>]*>.*?</script>", "", raw, flags=_re.DOTALL)
            text = _re.sub(r"<style[^>]*>.*?</style>", "", text, flags=_re.DOTALL)
            text = _re.sub(r"<[^>]+>", " ", text)
            text = _re.sub(r"\s+", " ", text).strip()
            if text:
                parts.append(f"### From: {url}\n{text[:max_chars // max(len(urls[:6]), 1)]}")
        except Exception as exc:
            parts.append(f"### From: {url}\n[fetch failed: {exc}]")
    return "\n\n".join(parts)


def run_pipeline(
    input_path: str,
    output_zip: str,
    course_hint: str = "",
    course_context: str = "",
    course_urls: list[str] | str = "",
    dry_plan: bool = False,
) -> PipelineReport:
    # Merge course_context into course_hint if provided (backwards compat)
    if course_context and not course_hint:
        course_hint = course_context

    # Extract URLs from the context (free text + URLs)
    import re
    context_urls: list[str] = []
    if course_hint:
        context_urls = re.findall(r"https?://[^\s)\]\"']+", course_hint)
    # Also include explicit course_urls if provided
    if isinstance(course_urls, str):
        for u in re.findall(r"https?://[^\s)\]\"']+", course_urls):
            if u not in context_urls:
                context_urls.append(u)
    elif isinstance(course_urls, list):
        for u in course_urls:
            if u not in context_urls:
                context_urls.append(u)

    # Fetch URL content for the prompt
    url_content = ""
    if context_urls:
        url_content = _fetch_url_content(context_urls)
        print(f"[url] fetched {len(context_urls)} URL(s) → {len(url_content)} chars of context", file=sys.stderr)

    started = datetime.now(timezone.utc).isoformat()
    docs = _extract_inputs(input_path)
    print(f"[1/5] ingested {len(docs)} document(s)", file=sys.stderr)
    for d in docs:
        print(f"      {d.filename}: {len(d.sections)} sections, {len(d.images)} images ({d.extraction})", file=sys.stderr)

    if dry_plan:
        from .convert import plan_course

        plan = plan_course(docs, course_hint)
        print(f"[2/5] DRY PLAN (no conversion) — {len(plan.sessions)} session(s):", file=sys.stderr)
        for s in plan.sessions:
            print(f"      {s.file}: {s.title} (pos {s.position}) — {len(s.pages)} pages", file=sys.stderr)
            for p in s.pages:
                print(f"        {p.order}. [{p.type}] {p.title}", file=sys.stderr)
        return PipelineReport(
            course=plan.course_title, model=settings.openai_deployment,
            prompt_version=f"{__version__}/{started}", started=started,
            finished=datetime.now(timezone.utc).isoformat(),
            docs=[d.filename for d in docs],
            warnings=plan.warnings,
        )

    from .convert import plan_course, convert_page, PageConversionError
    from .package import build_package
    from .validate import validate_package
    from .config import settings as st

    print("[2/5] planning course ...", file=sys.stderr)
    plan = plan_course(docs, course_hint)
    for w in plan.warnings:
        print(f"      warning: {w}", file=sys.stderr)

    media_manifest = sorted({i.suggested_name for i in d.images for d in docs})
    pages_by_file: dict[str, list[str]] = {}
    retries = 0

    print(f"[3/5] converting {sum(len(s.pages) for s in plan.sessions)} pages ...", file=sys.stderr)
    for s in plan.sessions:
        blocks = []
        for p in s.pages:
            md, n = convert_page(plan, s, p, docs, media_manifest, course_urls=course_urls, url_content=url_content)
            retries += n
            blocks.append(md)
            print(f"      {s.file} #{p.order} [{p.type}] {p.title}  (retries: {n})", file=sys.stderr)
        pages_by_file[s.file] = blocks

    workdir = Path(output_zip).parent / f".validate-{Path(output_zip).stem}"
    workdir.mkdir(parents=True, exist_ok=True)
    session_by_file = {s.file: s for s in plan.sessions}
    for idx, (fname, blocks) in enumerate(pages_by_file.items(), 1):
        s = session_by_file.get(fname)
        title = (s.title if s and s.title else fname.replace(".md", "").replace("-", " ").replace("_", " ").title())
        code = (s.code if s and s.code else "TBC")
        pos = (s.position if s and int(s.position) > 0 else idx)
        (workdir / fname).write_text(
            f"<!-- CANVAS_MODULE_START -->\nMODULE_TITLE: {title}\nMODULE_CODE: {code}\nMODULE_POSITION: {pos}\n<!-- CANVAS_MODULE_END -->\n\n"
            + "\n\n".join(blocks),
            encoding="utf-8",
        )
    media_dir = workdir / "media"
    media_dir.mkdir(exist_ok=True)
    seen = set()
    for img in (d.images for d in docs):
        for i in img:
            if i.suggested_name not in seen:
                seen.add(i.suggested_name)
                (media_dir / i.suggested_name).write_bytes(i.blob)

    print("[4/5] validating package ...", file=sys.stderr)
    issues = validate_package(workdir, media_dir)
    errors = [i for i in issues if i.severity == "error"]
    for i in issues:
        print(f"      [{i.severity}] {i.file}/{i.page} {i.rule}: {i.message}", file=sys.stderr)
    if errors:
        raise ValueError(f"validation failed with {len(errors)} error(s) — see above; no package emitted")

    import shutil

    report = PipelineReport(
        course=plan.course_title,
        model=settings.openai_deployment,
        prompt_version=f"{__version__}/{started}",
        started=started,
        finished=datetime.now(timezone.utc).isoformat(),
        docs=[d.filename for d in docs],
        files=sorted(pages_by_file.keys()),
        media=sorted(seen),
        issues=issues,
        retries=retries,
    )
    out = build_package(plan, pages_by_file, [i for d in docs for i in d.images], output_zip, report.to_dict())
    shutil.rmtree(workdir, ignore_errors=True)
    print(f"[5/5] package written: {out} ({out.stat().st_size:,} bytes)", file=sys.stderr)
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="course-converter processor")
    ap.add_argument("--input", required=True, help="folder or ZIP with pdf/docx/pptx")
    ap.add_argument("--output", default="packages/course.zip")
    ap.add_argument("--course-hint", default="", help="course title/shape hint for the planner")
    ap.add_argument("--course-urls", default="", help="further-reading URLs (newline/comma separated)")
    ap.add_argument("--dry-plan", action="store_true", help="stop after the course plan (no page conversion)")
    args = ap.parse_args()

    try:
        report = run_pipeline(
            args.input, args.output,
            course_hint=args.course_hint,
            course_urls=args.course_urls,
            dry_plan=args.dry_plan,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(report.to_dict(), indent=2))


if __name__ == "__main__":
    main()
