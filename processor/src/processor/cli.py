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


def _fetch_lab_reference(urls: list[str]) -> str:
    """Safely derive a clean lab reference list from GitHub repo URLs only.

    Deliberately does NOT fetch/dump arbitrary web content (that is an
    untrusted-injection surface). For a github.com repo URL we call the
    GitHub API (structured JSON) and return just the lab filenames as a
    bounded reference list. Non-GitHub URLs are left as plain links.
    """
    import json
    import re
    import urllib.request

    def gh_api(path: str):
        req = urllib.request.Request(
            "https://api.github.com" + path,
            headers={"User-Agent": "course-converter", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    lab_lists: dict[str, list[str]] = {}
    for url in urls[:6]:
        u = url.rstrip("/").rstrip(".")
        # github.com/{owner}/{repo} with an optional /tree|/blob/{branch}/{path}
        m = re.match(
            r"https?://github\.com/([^/]+)/([^/#?]+)"
            r"(?:/(?:tree|blob)/[^/]+/(.+))?"      # /tree/<branch>/<path>
            r"(?:/(.+))?$",                          # or a bare /<path>
            u,
        )
        if not m:
            continue
        owner, repo = m.group(1), m.group(2)
        sub = (m.group(3) or m.group(4) or "").strip("/")
        # find the labs folder under the given sub-path (or default)
        try:
            entries = gh_api(f"/repos/{owner}/{repo}/contents/{sub or ''}")
            names = [e["name"] for e in entries if e.get("name", "").lower().endswith(".md")]
            if not names:  # not a folder of .md — try one level up / the Labs dir
                lab_dir = sub + "/Labs" if not sub.lower().endswith("labs") else sub
                try:
                    entries = gh_api(f"/repos/{owner}/{repo}/contents/{lab_dir}")
                    names = [e["name"] for e in entries if e.get("name", "").lower().endswith(".md")]
                except Exception:
                    names = []
            if names:
                lab_lists[url] = sorted(names)
        except Exception:
            continue
    if not lab_lists:
        return ""
    parts = []
    for url, names in lab_lists.items():
        parts.append(f"Repo {url} — {len(names)} lab instruction files:\n" + "\n".join(f"- {n}" for n in names))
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

    # Split the operator context into (notes, urls). Notes = free text with the
    # URLs stripped out (so it's pure prose); urls = the further-reading links.
    import re
    raw_context = (course_hint or "").strip()
    context_urls: list[str] = re.findall(r"https?://[^\s)\"']+", raw_context)
    # Also include explicit course_urls if provided (legacy param)
    if isinstance(course_urls, str):
        for u in re.findall(r"https?://[^\s)\"']+", course_urls):
            if u not in context_urls:
                context_urls.append(u)
    elif isinstance(course_urls, list):
        for u in course_urls:
            if u not in context_urls:
                context_urls.append(u)
    # Notes = context with the URL tokens removed (bounded untrusted data)
    operator_notes = re.sub(r"https?://[^\s)\"']+", "", raw_context)
    operator_notes = re.sub(r"\s{2,}", " ", operator_notes).strip()

    # Safe lab reference (GitHub repo URLs only — clean filenames, no HTML)
    lab_reference = ""
    if context_urls:
        lab_reference = _fetch_lab_reference(context_urls)
        if lab_reference:
            print(f"[lab-ref] derived {len(lab_reference)} chars of clean lab reference", file=sys.stderr)

    started = datetime.now(timezone.utc).isoformat()
    docs = _extract_inputs(input_path)
    print(f"[1/5] ingested {len(docs)} document(s)", file=sys.stderr)
    for d in docs:
        print(f"      {d.filename}: {len(d.sections)} sections, {len(d.images)} images ({d.extraction})", file=sys.stderr)

    # LAP is the authoritative overarching source and must be present.
    from .convert import detect_lap
    lap = detect_lap(docs)
    if lap is None:
        raise ValueError(
            "No Learning & Assessment Plan (LAP) found in the document set. "
            "A LAP is required to provide the overarching course information "
            "(course title, units, delivery period, assessment schedule). "
            "Add the LAP file (e.g. 'Learning and Assessment Plan (F122A14).docx') to the upload and retry."
        )
    print(f"[lap] authoritative source: {lap.filename}", file=sys.stderr)

    if dry_plan:
        from .convert import plan_course

        plan = plan_course(docs, operator_notes, context_urls, lab_reference, lap.filename)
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
    plan = plan_course(docs, operator_notes, context_urls, lab_reference, lap.filename)
    for w in plan.warnings:
        print(f"      warning: {w}", file=sys.stderr)

    media_manifest = sorted({i.suggested_name for i in d.images for d in docs})
    pages_by_file: dict[str, list[str]] = {}
    retries = 0

    print(f"[3/5] converting {sum(len(s.pages) for s in plan.sessions)} pages ...", file=sys.stderr)
    for s in plan.sessions:
        blocks = []
        for p in s.pages:
            md, n = convert_page(plan, s, p, docs, media_manifest,
                                operator_notes=operator_notes, context_urls=context_urls,
                                lab_reference=lab_reference, lap_filename=lap.filename)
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
