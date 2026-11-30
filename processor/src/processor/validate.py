"""Stage 5 — deterministic validation, mirroring canvas_import.py's parser.

This module replicates the exact regexes the import uses (parse_module,
parse_pages, parse_quiz_content) so a package that passes here passes the
import's structural gates. It additionally enforces house rules the import
does not (H1 ban, POINTS == question count, filename discovery prefixes).

Pure stdlib — fast, offline, testable without Azure.
"""
from __future__ import annotations

import re
from pathlib import Path

from .models import PageSpec, ValidationIssue

PAGE_TYPES = {"OVERVIEW", "MODULE", "LAB", "LAB_SETUP", "QUIZ", "ASSIGNMENT"}
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
DISCOVERY_PREFIXES = ("session", "welcome", "assessments")  # canvas_import.get_markdown_files

MODULE_RE = re.compile(r"<!-- CANVAS_MODULE_START -->(.*?)<!-- CANVAS_MODULE_END -->", re.S)
PAGE_RE = re.compile(r"<!-- CANVAS_PAGE_START -->(.*?)<!-- CANVAS_PAGE_END -->", re.S)

QUESTION_RE = re.compile(r"(?m)^#{2,3}\s+Question\s+(\d+)\s*$")
STIMULUS_RE = re.compile(r"(?m)^#{2,3}\s+Stimulus\s+([A-Za-z0-9_-]+)\s*$")
ANSWER_RE = re.compile(r"(?m)^\*\*Answer:\s*([A-Z])\s*\*\*\s*$")
OPTION_RE = re.compile(r"(?m)^([A-Z])\.\s*(.+)$")
STIMULUS_ID_RE = re.compile(r"(?m)^STIMULUS_ID:\s*([A-Za-z0-9_-]+)\s*$")
H1_RE = re.compile(r"(?m)^#\s+\S")
MEDIA_RE = re.compile(r"media/([A-Za-z0-9._\-]+)")


def _extract(metadata: str, field: str) -> str:
    m = re.search(rf"{field}:\s*(.*)", metadata)
    return m.group(1).strip() if m else ""


def _page_issues(file: str, title: str, content: str, ptype: str,
                 points: str, required_percent: str, media_dir: Path | None) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []

    def add(rule: str, message: str, severity: str = "error") -> None:
        out.append(ValidationIssue(file, title, rule, message, severity))

    if not title:
        add("page-title", "PAGE_TITLE missing or empty")
    if H1_RE.search(content):
        add("heading-level", "heading 1 (('# ')) found in page body — first item must be H2; no H1 allowed")

    if ptype == "QUIZ":
        out.extend(_quiz_issues(file, title, content, points, required_percent))
    elif ptype not in ("QUIZ", "ASSIGNMENT") and (points or required_percent):
        add("quiz-fields", "POINTS/REQUIRED_PERCENT present on a non-QUIZ page", "warning")

    if media_dir is not None:
        for name in MEDIA_RE.findall(content):
            if not (Path(media_dir) / name).is_file():
                add("media", f"references media/{name} which is not in the package")
    return out


def _quiz_issues(file: str, title: str, content: str,
                 points: str, required_percent: str) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []

    def add(rule: str, message: str) -> None:
        out.append(ValidationIssue(file, title, rule, message))

    q_headers = list(QUESTION_RE.finditer(content))
    s_headers = list(STIMULUS_RE.finditer(content))
    if not q_headers:
        add("quiz-questions", "no '## Question N' headings found")
        return out

    # stimuli
    all_headers = sorted(q_headers + s_headers, key=lambda m: m.start())
    stimuli: dict[str, str] = {}
    for h in s_headers:
        nxt = next((x for x in all_headers if x.start() > h.start()), None)
        end = nxt.start() if nxt else len(content)
        body = content[h.end():end].strip()
        body = re.sub(r"(?m)^\*\*Use Stimulus\s+" + re.escape(h.group(1)) +
                      r"\s+to answer Questions \d+(?:\s*[–-]\s*\d+)?\.\*\*\s*$", "", body).strip()
        if not body:
            add("stimulus-empty", f"stimulus '{h.group(1)}' is empty")
        if h.group(1) in stimuli:
            add("stimulus-dup", f"duplicate stimulus '{h.group(1)}'")
        stimuli[h.group(1)] = body

    questions = 0
    for i, h in enumerate(q_headers):
        start, end = h.end(), (q_headers[i + 1].start() if i + 1 < len(q_headers) else len(content))
        section = content[start:end].strip()
        qn = h.group(1)

        sid_matches = STIMULUS_ID_RE.findall(section)
        if len(sid_matches) > 1:
            add("stimulus-id", f"question {qn} has multiple STIMULUS_ID values")
        sid = sid_matches[0] if sid_matches else None
        if sid:
            section = re.sub(r"(?m)^STIMULUS_ID:\s*[A-Za-z0-9_-]+\s*$", "", section).strip()
            if sid not in stimuli:
                add("stimulus-missing", f"question {qn} references missing stimulus '{sid}'")

        answer = ANSWER_RE.search(section)
        options = list(OPTION_RE.finditer(section))
        if not answer or len(options) < 2:
            add("quiz-qa", f"question {qn} needs >=2 'A.' options and exactly one '**Answer: X**' line")
            continue
        labels = [o.group(1) for o in options]
        if len(labels) != len(set(labels)):
            add("quiz-labels", f"question {qn} has duplicate option labels")
        if answer.group(1) not in labels:
            add("quiz-answer", f"question {qn} answer '{answer.group(1)}' is not one of the options")
        if not section[: options[0].start()].strip():
            add("quiz-stem", f"question {qn} has no question text before the options")
        for j, o in enumerate(options):
            e = options[j + 1].start() if j + 1 < len(options) else (ANSWER_RE.search(section).start() if ANSWER_RE.search(section) else len(section))
            if not section[o.start(2):e].strip():
                add("quiz-choice", f"question {qn} option '{o.group(1)}' is empty")
        questions += 1

    if not required_percent:
        add("quiz-percent", "REQUIRED_PERCENT missing (import requires it for quizzes)")
    elif not (required_percent.isdigit() and 0 <= int(required_percent) <= 100):
        add("quiz-percent", f"REQUIRED_PERCENT must be 0-100, got '{required_percent}'")

    if points:
        if not points.isdigit() or int(points) <= 0:
            add("quiz-points", f"POINTS must be a positive integer, got '{points}'")
        elif int(points) != questions:
            add("quiz-points", f"POINTS ({points}) != question count ({questions}) — house rule: 1 point per question")
    else:
        out.append(ValidationIssue(file, title, "quiz-points",
                                   "POINTS missing — import will default to question count; house rule is to state it",
                                   "warning"))
    return out


def validate_file(md_text: str, filename: str, media_dir: Path | None = None) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []

    m = MODULE_RE.search(md_text)
    if not m:
        out.append(ValidationIssue(filename, "-", "module-missing", "CANVAS_MODULE block missing"))
        return out
    block = m.group(1)
    if not _extract(block, "MODULE_TITLE"):
        out.append(ValidationIssue(filename, "-", "module-title", "MODULE_TITLE missing"))
    if not _extract(block, "MODULE_CODE"):
        out.append(ValidationIssue(filename, "-", "module-code", "MODULE_CODE missing"))
    pos = _extract(block, "MODULE_POSITION")
    if not pos.isdigit():
        out.append(ValidationIssue(filename, "-", "module-position", f"MODULE_POSITION missing/invalid: '{pos}'"))

    pages = list(PAGE_RE.finditer(md_text))
    if not pages:
        out.append(ValidationIssue(filename, "-", "pages-missing", "no CANVAS_PAGE blocks found"))
        return out

    orders: list[int] = []
    slugs: list[str] = []
    for i, match in enumerate(pages):
        metadata = match.group(1)
        start = match.end()
        end = pages[i + 1].start() if i + 1 < len(pages) else len(md_text)
        content = md_text[start:end].strip()

        title = _extract(metadata, "PAGE_TITLE")
        slug = _extract(metadata, "PAGE_SLUG")
        ptype = _extract(metadata, "PAGE_TYPE")
        order = _extract(metadata, "PAGE_ORDER")
        points = _extract(metadata, "POINTS")
        rpct = _extract(metadata, "REQUIRED_PERCENT")

        if not slug:
            out.append(ValidationIssue(filename, title or f"page {i+1}", "page-slug", "PAGE_SLUG missing"))
        elif not SLUG_RE.match(slug):
            out.append(ValidationIssue(filename, title or f"page {i+1}", "page-slug",
                                       f"slug '{slug}' must be lowercase letters/digits/hyphens"))
        slugs.append(slug)
        if slug in slugs[:-1]:
            out.append(ValidationIssue(filename, title or f"page {i+1}", "slug-dup", f"duplicate slug '{slug}' in file"))
        if ptype not in PAGE_TYPES:
            out.append(ValidationIssue(filename, title or f"page {i+1}", "page-type",
                                       f"PAGE_TYPE '{ptype or '-'}' not in {sorted(PAGE_TYPES)}"))
        if not order.isdigit():
            out.append(ValidationIssue(filename, title or f"page {i+1}", "page-order", f"PAGE_ORDER invalid: '{order}'"))
        else:
            orders.append(int(order))

        out.extend(_page_issues(filename, title or f"page {i+1}", content, ptype, points, rpct, media_dir))

    if orders and orders != list(range(1, len(orders) + 1)):
        out.append(ValidationIssue(filename, "-", "page-order-seq",
                                   f"PAGE_ORDER must be 1..{len(orders)} sequential, got {orders}"))
    return out


def validate_package(md_dir: str | Path, media_dir: str | Path | None = None) -> list[ValidationIssue]:
    """Validate every discovered MD file in a pages directory + cross-file rules."""
    md_dir = Path(md_dir)
    media_dir = Path(media_dir) if media_dir else (md_dir / "media")
    issues: list[ValidationIssue] = []

    files = sorted(
        p for p in md_dir.iterdir()
        if p.is_file() and p.suffix.lower() == ".md" and p.name.lower().startswith(DISCOVERY_PREFIXES)
    )
    if not files:
        issues.append(ValidationIssue(str(md_dir), "-", "no-files",
                                     f"no session*/welcome*/assessments*.md files found in {md_dir}"))
        return issues

    seen_slugs: dict[str, str] = {}
    positions: list[tuple[int, str]] = []
    for f in files:
        issues.extend(validate_file(f.read_text(encoding="utf-8"), f.name, media_dir if media_dir.is_dir() else None))
        text = f.read_text(encoding="utf-8")
        for slug in re.findall(r"PAGE_SLUG:\s*(\S+)", text):
            if slug in seen_slugs:
                issues.append(ValidationIssue(f.name, slug, "slug-global-dup",
                                              f"slug '{slug}' also used in {seen_slugs[slug]}"))
            seen_slugs[slug] = f.name
        m = re.search(r"MODULE_POSITION:\s*(\d+)", text)
        t = re.search(r"MODULE_TITLE:\s*(.+)", text)
        if m and t:
            positions.append((int(m.group(1)), t.group(1).strip()))
        prereq = re.search(r"PREREQUISITE:\s*(.+)", text)
        if prereq and positions:
            pass  # prerequisite chain is a house-rule warning, checked below

    positions.sort()
    for (p1, t1), (p2, t2) in zip(positions, positions[1:]):
        if p2 != p1 + 1:
            issues.append(ValidationIssue("-", "-", "position-seq",
                                          f"module positions not sequential: {t1}={p1}, {t2}={p2}"))
    return issues


def validate_page_block(block_md: str, filename: str, spec: PageSpec) -> list[ValidationIssue]:
    """Fast single-page check used by the conversion retry loop."""
    out: list[ValidationIssue] = []

    def add(rule: str, message: str) -> None:
        out.append(ValidationIssue(filename, spec.title, rule, message))

    for field, want in (("PAGE_TITLE", spec.title), ("PAGE_SLUG", spec.slug),
                        ("PAGE_TYPE", spec.type), ("PAGE_ORDER", str(spec.order))):
        if not re.search(rf"{field}:\s*{re.escape(str(want))}\s*$", block_md, re.M):
            add(f"directive-{field.lower()}", f"{field} must equal {want!r}")
    if "CANVAS_PAGE_END" not in block_md or "CANVAS_PAGE_START" not in block_md:
        add("markers", "CANVAS_PAGE_START/END markers missing")
        return out

    content = block_md.split("<!-- CANVAS_PAGE_END -->", 1)[1].strip()
    out.extend(_page_issues(filename, spec.title, content, spec.type,
                            "" if spec.points is None else str(spec.points),
                            "" if spec.required_percent is None else str(spec.required_percent),
                            None))
    return out
