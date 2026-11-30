"""Stage 1+2 — ingest and layout extraction.

PDF  -> Azure AI Document Intelligence (prebuilt layout model; returns
        Markdown + image list).
DOCX -> python-docx (deterministic: heading levels, tables, images kept).
PPTX -> python-pptx (slides -> sections; speaker notes included).

The choice is deliberate: DI's layout model is the right tool for scanned/
typeset PDFs, but Word/PowerPoint already carry structure — parsing them
deterministically is cheaper and loses less than a round-trip through an
OCR-style model.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path

from .config import settings
from .models import ImageRef, Section, SourceDoc


def ingest(paths: list[str | Path]) -> list[SourceDoc]:
    docs = []
    for i, p in enumerate(paths, 1):
        p = Path(p)
        kind = p.suffix.lower().lstrip(".")
        if kind not in ("pdf", "docx", "pptx"):
            raise ValueError(f"unsupported input type: {p.name} (pdf/docx/pptx only)")
        doc_id = f"d{i:02d}"
        raw = p.read_bytes()
        if kind == "pdf":
            docs.append(_extract_pdf(doc_id, p.name, raw))
        elif kind == "docx":
            docs.append(_extract_docx(doc_id, p.name, raw))
        else:
            docs.append(_extract_pptx(doc_id, p.name, raw))
    return docs


# ── PDF: Azure AI Document Intelligence ─────────────────────────────────

def _extract_pdf(doc_id: str, name: str, raw: bytes) -> SourceDoc:
    settings.require_di()
    from azure.ai.documentintelligence import DocumentIntelDocumentClient
    from azure.core.credentials import AzureKeyCredential

    credential = (
        AzureKeyCredential(settings.di_api_key)
        if settings.di_api_key
        else None  # managed identity fallback (App Service)
    )
    client = DocumentIntelDocumentClient(
        endpoint=settings.di_endpoint,
        credential=credential or _default_credential(),
    )
    poller = client.begin_analyze_document(
        "prebuilt-layout",
        raw,
        name=name,
        output_content_format="markdown",
        output_image_format="png",
    )
    result = poller.result()

    md = result.content or ""
    images = _di_images(result)
    doc = SourceDoc(
        doc_id=doc_id,
        filename=name,
        kind="pdf",
        title=_title_from_md(md) or name,
        extraction="di",
        images=images,
    )
    doc.sections = _split_markdown_sections(doc_id, md)
    return doc


def _default_credential():
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential()


def _di_images(result) -> list[ImageRef]:
    """Pull image blobs out of the DI result (images.list)."""
    out: list[ImageRef] = []
    try:
        listing = result.images.list()
        for i, img in enumerate(listing, 1):
            blob = img.content if isinstance(img.content, (bytes, bytearray)) else img.content.read()
            out.append(
                ImageRef(
                    doc_id="",
                    original_name=f"di-image-{i}",
                    suggested_name=f"figure-{i:02d}.png",
                    blob=bytes(blob),
                    content_type="image/png",
                )
            )
    except Exception:
        pass  # some results omit the image collection; not fatal
    return out


def _title_from_md(md: str) -> str:
    m = re.search(r"^#\s+(.+)$", md, re.M)
    return m.group(1).strip() if m else ""


def _split_markdown_sections(doc_id: str, md: str) -> list[Section]:
    """Split DI Markdown into heading-anchored sections (reading order)."""
    sections: list[Section] = []
    cur: dict = {"level": 0, "heading": "", "lines": [], "tables": []}

    def flush() -> None:
        text = "\n".join(cur["lines"]).strip()
        if text or cur["heading"] or cur["tables"]:
            sections.append(
                Section(
                    id=f"{doc_id}#s-{len(sections) + 1:03d}",
                    doc_id=doc_id,
                    level=cur["level"],
                    heading=cur["heading"],
                    text=text,
                    tables=[t for t in cur["tables"] if t],
                )
            )
        cur.update({"level": 0, "heading": "", "lines": [], "tables": []})

    table: list[list[str]] = []

    def close_table() -> None:
        nonlocal table
        if table:
            cur["tables"].append(table)
            table = []

    for line in md.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            close_table()
            flush()
            cur["level"], cur["heading"] = len(m.group(1)), m.group(2).strip()
            continue
        if re.match(r"^\s*\|.*\|\s*$", line):
            if re.fullmatch(r"\s*\|[\s:|-]+\|\s*", line):
                continue  # markdown separator row
            table.append([c.strip() for c in line.strip().strip("|").split("|")])
            continue
        close_table()
        cur["lines"].append(line)
    close_table()
    flush()
    return sections


# ── DOCX: python-docx ───────────────────────────────────────────────────

def _extract_docx(doc_id: str, name: str, raw: bytes) -> SourceDoc:
    import docx

    d = docx.Document(io.BytesIO(raw))
    doc = SourceDoc(doc_id=doc_id, filename=name, kind="docx", title=name, extraction="python-docx")

    n = 0
    current = Section(id="", doc_id=doc_id, level=0, heading="", text="")
    for block in _docx_body_blocks(d):
        if block[0] == "para":
            text, level = block[1]
            if level >= 1:  # heading -> new section
                if current.text.strip() or current.heading:
                    current.id = f"{doc_id}#s-{n:03d}"
                    n += 1
                    doc.sections.append(current)
                n += 1
                current = Section(id="", doc_id=doc_id, level=level, heading=text.strip())
            else:
                current.text = (current.text + "\n" + text).strip() if text.strip() else current.text
        else:  # table
            table = block[1]
            doc_images = []  # tables don't carry our image refs
            current.tables.append(table)
    if current.text.strip() or current.heading or current.tables:
        current.id = f"{doc_id}#s-{n:03d}"
        doc.sections.append(current)

    doc.images = _docx_images(d, doc_id)
    doc.pages = len(d.sections)
    return doc


def _docx_body_blocks(d):
    """Yield ('para', (text, level)) / ('table', rows) in body order."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    def level_of(p: Paragraph) -> int:
        style = (p.style.name or "").lower()
        m = re.match(r"heading\s*(\d)", style)
        return int(m.group(1)) if m else (0 if style.startswith(("body", "normal")) else 0)

    from docx.document import Document as _Doc
    from docx.oxml.ns import qn

    body = d.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            p = Paragraph(child, d)
            yield ("para", (p.text, level_of(p)))
        elif child.tag == qn("w:tbl"):
            t = Table(child, d)
            rows = [[c.text.strip() for c in row.cells] for row in t.rows]
            yield ("table", rows)


def _docx_images(d, doc_id) -> list[ImageRef]:
    out = []
    for i, rel in enumerate(d.part.rels.values(), 1):
        if "image" in (rel.reltype or ""):
            part = rel.target_part
            name = Path(rel.target_ref).name
            out.append(
                ImageRef(
                    doc_id=doc_id,
                    original_name=name,
                    suggested_name=f"{Path(name).stem}-{i:02d}{Path(name).suffix or '.png'}",
                    blob=part.blob,
                    content_type=part.content_type,
                )
            )
    return out


# ── PPTX: python-pptx ───────────────────────────────────────────────────

def _extract_pptx(doc_id: str, name: str, raw: bytes) -> SourceDoc:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(raw))
    doc = SourceDoc(doc_id=doc_id, filename=name, kind="pptx", title=name, extraction="python-pptx")
    n = 0
    for slide in prs.slides:
        n += 1
        texts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = "\n".join(p.text for p in shape.text_frame.paragraphs if p.text.strip())
                if t:
                    texts.append(t)
            if getattr(shape, "has_table", False) and shape.has_table:
                rows = [[c.text.strip() for c in row.cells] for row in shape.table.rows]
                if doc.sections and doc.sections[-1].level == n and doc.sections[-1].heading == f"Slide {n}":
                    doc.sections[-1].tables.append(rows)
                else:
                    # create section lazily below if needed
                    _attach_table(doc, doc_id, n, rows)
        notes = ""
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
        if texts or notes:
            doc.sections.append(
                Section(
                    id=f"{doc_id}#s-{n:03d}",
                    doc_id=doc_id,
                    level=1,
                    heading=f"Slide {n}",
                    text="\n".join(texts) + (("\nNotes: " + notes) if notes else ""),
                )
            )
        else:
            _attach_table(doc, doc_id, n, [])
    doc.pages = n
    return doc


def _attach_table(doc: SourceDoc, doc_id: str, slide_n: int, rows) -> None:
    for s in reversed(doc.sections):
        if s.heading == f"Slide {slide_n}":
            s.tables.append(rows)
            return
    doc.sections.append(
        Section(
            id=f"{doc_id}#s-{slide_n:03d}",
            doc_id=doc_id,
            level=1,
            heading=f"Slide {slide_n}",
            tables=[rows] if rows else [],
        )
    )
