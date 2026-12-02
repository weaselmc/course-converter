"""Stage 3+4 — GPT-4o planning and per-page conversion with validation retry.

Model choice: gpt-4o on Azure OpenAI.
- 128k context fits whole-session source slices.
- temperature 0.0: conversion is a deterministic-feeling task; any
  sampling variance is a defect risk (invented URLs, drifted grammar).
- json_object mode for the plan step; free-form (but tightly specified)
  output for pages, because the import grammar includes HTML comment
  markers that JSON-escaping would only bloat.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from openai import AzureOpenAI, OpenAI

from .config import settings
from .models import CoursePlan, PageSpec, Section, SessionSpec, SourceDoc, ValidationIssue


def _client() -> AzureOpenAI:
    settings.require_openai()
    if settings.openai_api_key:
        return AzureOpenAI(
            azure_endpoint=settings.openai_endpoint,
            api_key=settings.openai_api_key,
            api_version=settings.openai_api_version,
        )
    # Managed identity (Azure App Service) — token via DefaultAzureCredential
    from azure.identity import DefaultAzureCredential

    return AzureOpenAI(
        azure_endpoint=settings.openai_endpoint,
        azure_ad_token=DefaultAzureCredential().get_token(
            f"{settings.openai_endpoint.rstrip('/')}/.default"
        ).token,
        api_version=settings.openai_api_version,
    )


def _chat(system: str, user: str, max_tokens: int, json_mode: bool = False) -> str:
    client = _client()
    kwargs: dict = dict(
        model=settings.openai_deployment,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=settings.temperature,
        max_tokens=max_tokens,
    )
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    resp = client.chat.completions.create(**kwargs)
    return resp.choices[0].message.content or ""


def _prompt(name: str) -> str:
    p = Path(settings.prompt_dir) / name
    return p.read_text(encoding="utf-8")


# ── Course plan ──────────────────────────────────────────────────────────

def _source_digest(docs: list[SourceDoc]) -> str:
    """Compact digest of all source structure (headings + stats), not full text."""
    out = []
    for d in docs:
        out.append(f"## DOC {d.doc_id}: {d.filename} ({d.kind}, {len(d.sections)} sections)")
        for s in d.sections:
            head = f"{'#' * max(1, min(s.level, 6))} {s.heading}" if s.heading else "(body)"
            extra = f" [table {len(s.tables)}]" if s.tables else ""
            out.append(f"  - {s.id}: {head}{extra} — {len(s.text)} chars")
    return "\n".join(out)


def plan_course(docs: list[SourceDoc], course_hint: str = "") -> CoursePlan:
    system = _prompt("system_prompt_plan.md")
    user = (
        f"COURSE HINT (from the user, may be empty):\n{course_hint or '(none)'}\n\n"
        f"SOURCE DOCUMENT DIGEST:\n{_source_digest(docs)}\n\n"
        "Produce the course plan JSON now."
    )
    raw = _chat(system, user, settings.max_tokens_plan, json_mode=True)
    data = _extract_json(raw)
    plan = _plan_from_dict(data)
    return plan


def _extract_json(raw: str) -> dict:
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            return json.loads(m.group(0))
        raise


def _plan_from_dict(d: dict) -> CoursePlan:
    c = d.get("course", d)
    sessions = []
    for s in d.get("sessions", []):
        pages = [
            PageSpec(
                file=s.get("file", ""),
                title=p.get("title", ""),
                slug=p.get("slug", ""),
                type=p.get("type", "MODULE"),
                order=int(p.get("order", i + 1)),
                points=p.get("points"),
                required_percent=p.get("required_percent"),
                source_refs=p.get("source_refs", []),
                notes=p.get("notes", ""),
            )
            for i, p in enumerate(s.get("pages", []))
        ]
        sessions.append(
            SessionSpec(
                file=s.get("file", f"session-{len(sessions) + 1}.md"),
                title=s.get("title", f"Session {len(sessions) + 1}"),
                code=s.get("code", ""),
                position=int(s.get("position", 0)),
                prerequisite=s.get("prerequisite", ""),
                pages=pages,
                notes=s.get("notes", ""),
            )
        )
    return CoursePlan(
        course_title=c.get("title", ""),
        course_code=c.get("code", ""),
        cluster=c.get("cluster", ""),
        start_position=int(c.get("start_position", 1)),
        sessions=sessions,
        welcome_titles=c.get("welcome_pages", []),
        warnings=d.get("warnings", []),
    )


# ── Per-page conversion ──────────────────────────────────────────────────

def _resolve_sources(docs: list[SourceDoc], refs: list[str]) -> list[Section]:
    by_id = {s.id: (d, s) for d in docs for s in d.sections}
    out = []
    for r in refs:
        if r in by_id:
            out.append(by_id[r][1])
        else:
            # tolerate "doc01" style refs -> first sections of that doc
            for d in docs:
                if d.doc_id == r:
                    out.extend(d.sections[:3])
                    break
    return out


def convert_page(
    plan: CoursePlan,
    session: SessionSpec,
    page: PageSpec,
    docs: list[SourceDoc],
    media_manifest: list[str],
    on_retry: str | None = None,
    course_urls: list[str] | str = "",
    url_content: str = "",
) -> tuple[str, int]:
    """Convert one page. Returns (md_block, retry_count). Raises on final failure."""
    system = _prompt("system_prompt_page.md")

    sections = _resolve_sources(docs, page.source_refs)
    src = "\n\n".join(
        f"### SOURCE {s.id} — {s.heading or 'body'}\n{s.text}"
        + (("\nTABLE:\n" + _table_md(t)) if (t := s.tables[:1]) else "")
        for s in sections
    ) or "(no source material assigned — emit the page with honest placeholders)"

    # Normalize course_urls to a list of URL strings
    urls: list[str] = []
    if isinstance(course_urls, str):
        urls = [u.strip() for u in re.split(r"[\n,]", course_urls) if u.strip().startswith("http")]
    elif isinstance(course_urls, (list, tuple)):
        urls = [str(u).strip() for u in course_urls if str(u).strip().startswith("http")]

    urls_block = ""
    if urls:
        urls_block = (
            "\nFURTHER-READING URLS (weave the most relevant ones into this page as Markdown links "
            "where they genuinely add value — e.g. a 'For further reading' line or inline alongside the "
            "concept they document. Do NOT dump all of them on every page; use 1-3 per page max, only "
            "where they fit):\n"
            + "\n".join(f"- {u}" for u in urls)
            + "\n"
        )
        if url_content:
            urls_block += (
                "\nFETCHED CONTENT FROM THOSE URLS (use this to inform the page — lab names, durations, "
                "structure, prerequisites. Weave the specifics in rather than just linking):\n"
                + url_content[:8000]
                + "\n"
            )

    user = (
        f"COURSE CONTEXT\n"
        f"course: {plan.course_title} ({plan.course_code})\n"
        f"cluster: {plan.cluster}\n"
        f"session: {session.title} (position {session.position})\n"
        f"prerequisite session title: {session.prerequisite or '(none)'}\n"
        f"media manifest (the ONLY allowed media/ filenames): {media_manifest or '[]'}\n\n"
        f"{urls_block}"
        f"PAGE SPEC (follow exactly)\n"
        f"file: {session.file}\n"
        f"PAGE_TITLE: {page.title}\n"
        f"PAGE_SLUG: {page.slug}\n"
        f"PAGE_TYPE: {page.type}\n"
        f"PAGE_ORDER: {page.order}\n"
        + (f"POINTS: {page.points}\n" if page.points is not None else "")
        + (f"REQUIRED_PERCENT: {page.required_percent}\n" if page.required_percent is not None else "")
        + (f"notes: {page.notes}\n" if page.notes else "")
        + "\n"
        f"SOURCE SECTIONS\n{src}\n\n"
        "Emit the single page block now."
    )

    last_issues = ""
    attempts = settings.max_conversion_retries
    md = ""
    for attempt in range(1, attempts + 1):
        md = _chat(system, user + last_issues, settings.max_tokens_page)
        md = _fence_strip(md)
        issues = _page_issues(session, page, md)
        if not issues:
            return md, attempt - 1
        lines = [f"- {i.rule}: {i.message}" for i in issues]
        last_issues = (
            "\n\nVALIDATION FAILURES from your previous output (fix all, re-emit the full page block):\n"
            + "\n".join(lines)
        )
        if on_retry:
            on_retry(f"page {page.title}: attempt {attempt} failed ({len(issues)} issues)")
    raise PageConversionError(page, last_issues)


def _table_md(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    def _cell(c) -> str:
        if isinstance(c, str):
            return c.replace("\n", " ").replace("|", "\\|").strip()
        if isinstance(c, (list, tuple)):
            return " ".join(_cell(x) for x in c if str(x).strip())
        return str(c).replace("\n", " ").replace("|", "\\|").strip()
    head = [_cell(c) for c in rows[0]]
    body = [[_cell(c) for c in r] for r in rows[1:]]
    out = ["| " + " | ".join(head) + " |", "|" + "|".join(["---"] * len(head)) + "|"]
    out += ["| " + " | ".join(r + [""] * (len(head) - len(r))) + " |" for r in body]
    return "\n".join(out)


def _fence_strip(md: str) -> str:
    md = md.strip()
    m = re.match(r"^```[a-zA-Z]*\n(.*)\n?```$", md, re.S)
    return m.group(1).strip() if m else md


def _page_issues(session: SessionSpec, page: PageSpec, md: str) -> list[ValidationIssue]:
    """Fast pre-check mirroring validate.validate_file for a single page block."""
    from .validate import validate_page_block

    return validate_page_block(md, session.file, page)


class PageConversionError(RuntimeError):
    def __init__(self, page: PageSpec, issues: str):
        super().__init__(f"page '{page.title}' failed validation after retries")
        self.page = page
        self.issues = issues
