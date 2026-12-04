"""Refine — adjust an existing generated MD page and re-validate.

This is the "iterate on previous output" workflow: the user has a package
(session-N.md) from an earlier run and wants to adjust a page (rewrite a
section, change a quiz question, tighten the wording). We:

1. Parse the file into its module block + page blocks (offsets preserved).
2. Select the target page (by order, slug, or title — case-insensitive).
3. Ask GPT-4o to RE-Emit that one page block, applying the user's
   instruction, preserving the directive fields and everything the
   instruction doesn't touch. Original source docs (if supplied) are
   re-attached as the factual authority.
4. Validate the refined block (same house rules as conversion), retrying
   with the validation feedback.
5. Splice it back into the file and re-validate the whole file.

Only the page BODY is allowed to change; the directive block (TITLE/SLUG/
TYPE/ORDER/POINTS/REQUIRED_PERCENT) must stay identical — this keeps the
file import-safe and the change surgical.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from .config import settings
from .convert import _chat, _fence_strip, _prompt, _table_md
from .models import PageSpec, SourceDoc, ValidationIssue
from .validate import MODULE_RE, PAGE_RE, _extract, validate_file, validate_page_block


@dataclass
class ParsedPage:
    file: str
    title: str
    slug: str
    ptype: str
    order: int
    points: str
    required_percent: str
    content: str
    block_start: int      # offset of "<!-- CANVAS_PAGE_START -->" for this page
    block_end: int        # end of this page's full span (body end = next page start, or EOF)


@dataclass
class ParsedFile:
    filename: str
    module_title: str = ""
    module_code: str = ""
    module_position: str = ""
    module_raw: str = ""
    pages: list[ParsedPage] = field(default_factory=list)


def parse_file(md_text: str, filename: str) -> ParsedFile:
    pf = ParsedFile(filename=filename)
    m = MODULE_RE.search(md_text)
    if m:
        block = m.group(1)
        pf.module_title = _extract(block, "MODULE_TITLE")
        pf.module_code = _extract(block, "MODULE_CODE")
        pf.module_position = _extract(block, "MODULE_POSITION")
        pf.module_raw = m.group(0)
    pages = list(PAGE_RE.finditer(md_text))
    for i, match in enumerate(pages):
        metadata = match.group(1)
        body_start = match.end()
        body_end = pages[i + 1].start() if i + 1 < len(pages) else len(md_text)
        pf.pages.append(
            ParsedPage(
                file=filename,
                title=_extract(metadata, "PAGE_TITLE"),
                slug=_extract(metadata, "PAGE_SLUG"),
                ptype=_extract(metadata, "PAGE_TYPE"),
                order=int(_extract(metadata, "PAGE_ORDER") or 0),
                points=_extract(metadata, "POINTS"),
                required_percent=_extract(metadata, "REQUIRED_PERCENT"),
                content=md_text[body_start:body_end].strip(),
                block_start=match.start(),
                block_end=body_end,  # full page span: directive block + body
            )
        )
    return pf


def list_pages(md_text: str, filename: str) -> dict:
    pf = parse_file(md_text, filename)
    return {
        "filename": filename,
        "module": {
            "title": pf.module_title,
            "code": pf.module_code,
            "position": pf.module_position,
        },
        "pages": [
            {
                "order": p.order,
                "title": p.title,
                "slug": p.slug,
                "type": p.ptype,
                "points": p.points or None,
                "required_percent": p.required_percent or None,
                "content_chars": len(p.content),
            }
            for p in sorted(pf.pages, key=lambda x: x.order)
        ],
    }


def _select_page(pf: ParsedFile, selector: str) -> ParsedPage:
    sel = (selector or "").strip()
    if not sel:
        raise ValueError("page selector is empty")
    # exact order
    if sel.isdigit():
        n = int(sel)
        for p in pf.pages:
            if p.order == n:
                return p
    pages = sorted(pf.pages, key=lambda x: x.order)
    low = sel.lower()
    for p in pages:
        if p.slug.lower() == low or p.title.lower() == low:
            return p
    for p in pages:
        if low in p.title.lower() or low in p.slug.lower():
            return p
    avail = ", ".join(f"#{p.order} {p.title}" for p in pages)
    raise ValueError(f"page '{sel}' not found in {pf.filename} (available: {avail})")


def _spec_from_page(p: ParsedPage) -> PageSpec:
    return PageSpec(
        file=p.file,
        title=p.title,
        slug=p.slug,
        type=p.ptype,  # type: ignore[arg-type]
        order=p.order,
        points=int(p.points) if p.points else None,
        required_percent=int(p.required_percent) if p.required_percent else None,
    )


def refine_page(
    md_text: str,
    filename: str,
    selector: str,
    instruction: str,
    docs: list[SourceDoc] | None = None,
    media_manifest: list[str] | None = None,
    max_retries: int | None = None,
) -> tuple[str, dict]:
    """Refine one page in place. Returns (new_md_text, report_dict)."""
    if not instruction or not instruction.strip():
        raise ValueError("an adjustment instruction is required")

    pf = parse_file(md_text, filename)
    if not pf.pages:
        raise ValueError(f"no CANVAS_PAGE blocks found in {filename}")
    page = _select_page(pf, selector)
    spec = _spec_from_page(page)

    system = _prompt("system_prompt_refine.md")

    # re-attach source material if supplied (facts authority for the revision)
    src = ""
    if docs:
        # best-effort: prefer sections whose heading relates to the page title;
        # otherwise give the first few sections of each doc.
        related: list = []
        for d in docs:
            rel = [s for s in d.sections if page.title.lower()[:12] in s.heading.lower()]
            related.extend(rel or d.sections[:4])
        src = "\n\n".join(
            f"### SOURCE {s.id} — {s.heading or 'body'}\n{s.text}"
            + ((f"\nTABLE:\n{_table_md(t)}") if (t := s.tables[:1]) else "")
            for s in related[:12]
        )

    existing_block = md_text[page.block_start:page.block_end]
    user = (
        f"SESSION CONTEXT\n"
        f"module: {pf.module_title} (code {pf.module_code or '-'}, position {pf.module_position or '-'})\n"
        f"file: {filename}\n\n"
        f"EXISTING PAGE BLOCK (current, authoritative for anything you keep)\n"
        f"{existing_block}\n\n"
        f"DIRECTIVE FIELDS (must be emitted UNCHANGED)\n"
        f"PAGE_TITLE: {spec.title}\n"
        f"PAGE_SLUG: {spec.slug}\n"
        f"PAGE_TYPE: {spec.type}\n"
        f"PAGE_ORDER: {spec.order}\n"
        + (f"POINTS: {spec.points}\n" if spec.points is not None else "")
        + (f"REQUIRED_PERCENT: {spec.required_percent}\n" if spec.required_percent is not None else "")
        + (f"\nSOURCE SECTIONS (factual authority)\n{src}\n" if src else "")
        + (f"\nMEDIA MANIFEST (only allowed media/ files): {media_manifest or '[]'}\n" if media_manifest is not None else "")
        + f"\nUSER INSTRUCTION (apply exactly)\n{instruction}\n\n"
        "Emit the single revised page block now (full block, markers included)."
    )

    last_issues = ""
    attempts = max_retries if max_retries is not None else settings.max_conversion_retries
    refined = ""
    retries = 0
    for attempt in range(1, attempts + 1):
        refined = _fence_strip(_chat(system, user + last_issues, settings.max_tokens_page, role="refine"))
        issues = _page_issues_for(refined, filename, spec)
        if not issues:
            retries = attempt - 1
            break
        last_issues = (
            "\n\nVALIDATION FAILURES from your previous output (fix all, re-emit the full page block):\n"
            + "\n".join(f"- {i.rule}: {i.message}" for i in issues)
        )
        retries = attempt
    else:
        raise ValueError(
            f"page '{spec.title}' failed validation after {attempts} refinement attempt(s):\n{last_issues}"
        )

    # enforce directive identity (the spec is fixed; if the model drifted,
    # replace its directive block with the canonical one)
    refined = _force_directives(refined, spec)

    # Deterministic cleanup: strip lecturer instructions, Blackboard→Canvas,
    # and any unfilled placeholders the model may have reintroduced.
    from .postprocess import clean_md
    refined = clean_md(refined)

    # splice the refined page back, replacing the full span (directive + body),
    # with clean blank-line separation so the page stays import-safe
    before = md_text[:page.block_start].rstrip("\n")
    after = md_text[page.block_end:].strip()
    refined = refined.strip()
    parts = [p for p in (before, refined, after) if p]
    new_text = "\n\n".join(parts) + "\n"

    # final whole-file validation (best-effort; media dir unknown here)
    file_issues = validate_file(new_text, filename, media_dir=None)
    report = {
        "filename": filename,
        "module_title": pf.module_title,
        "page_title": spec.title,
        "page_slug": spec.slug,
        "page_type": spec.type,
        "instruction": instruction,
        "retries": retries,
        "chars_before": len(page.content),
        "chars_after": len(_content_of_block(refined)),
        "file_issues": [asdict(i) for i in file_issues],
        "file_errors": [asdict(i) for i in file_issues if i.severity == "error"],
    }
    return new_text, report


def _content_of_block(block: str) -> str:
    parts = block.split("<!-- CANVAS_PAGE_END -->", 1)
    return parts[1].strip() if len(parts) == 2 else ""


def _page_issues_for(block_md: str, filename: str, spec: PageSpec) -> list[ValidationIssue]:
    return validate_page_block(block_md, filename, spec)


def _force_directives(block: str, spec: PageSpec) -> str:
    """Ensure the emitted directive block matches the canonical spec exactly."""
    m = re.search(r"<!-- CANVAS_PAGE_START -->\s*(.*?)<!-- CANVAS_PAGE_END -->", block, re.S)
    if not m:
        return block
    directive = (
        "PAGE_TITLE: " + spec.title + "\n"
        + "PAGE_SLUG: " + spec.slug + "\n"
        + "PAGE_TYPE: " + spec.type + "\n"
        + "PAGE_ORDER: " + str(spec.order) + "\n"
        + (("POINTS: " + str(spec.points) + "\n") if spec.points is not None else "")
        + (("REQUIRED_PERCENT: " + str(spec.required_percent) + "\n") if spec.required_percent is not None else "")
    )
    replacement = "<!-- CANVAS_PAGE_START -->\n" + directive.rstrip("\n") + "\n<!-- CANVAS_PAGE_END -->"
    return block[: m.start()] + replacement + block[m.end():]


def parse_md_to_docs(md_texts: dict[str, str]) -> list[SourceDoc]:
    """Treat uploaded prior MD files as coarse source docs (for refine context).

    Splits each MD on headings into sections so refine_page can reference them.
    """
    from .extract import _split_markdown_sections
    from .models import SourceDoc, Section

    docs: list[SourceDoc] = []
    for i, (name, text) in enumerate(md_texts.items(), 1):
        doc_id = f"md{i:02d}"
        doc = SourceDoc(doc_id=doc_id, filename=name, kind="docx", title=name, extraction="prior-md")
        sections = _split_markdown_sections(doc_id, text)
        doc.sections = sections
        if not doc.sections and text.strip():
            doc.sections = [Section(id=f"{doc_id}#s-001", doc_id=doc_id, level=0, heading="", text=text.strip())]
        docs.append(doc)
    return docs
