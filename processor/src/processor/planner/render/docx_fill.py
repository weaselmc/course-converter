"""Reusable helpers for filling swappable DOCX templates.

The strategy that makes templates swappable: locate each target table by the
text in its HEADER rows (anchor labels), not by position. For repeating tables
(units, assessments, sessions) we clear the data rows and re-add one row per
data item by deep-copying a "sample" row's XML — so cell widths/borders/fonts
from whatever template you drop in are preserved.
"""
from __future__ import annotations

import copy
from typing import Iterable
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.oxml.ns import qn


def iter_blocks(parent):
    body = parent.element.body
    for child in body.iterchildren():
        if child.tag == qn('w:p'):
            yield Paragraph(child, parent)
        elif child.tag == qn('w:tbl'):
            yield Table(child, parent)


def all_tables(doc: Document) -> list[Table]:
    out = []
    for b in iter_blocks(doc):
        if isinstance(b, Table):
            out.append(b)
    return out


def cell_texts(row) -> list[str]:
    """Distinct cell texts in a row (merged cells collapsed)."""
    seen = []
    done = set()
    for c in row.cells:
        if id(c._tc) in done:
            continue
        done.add(id(c._tc))
        seen.append(c.text.strip())
    return seen


def table_has_anchors(table: Table, anchors: list[str]) -> bool:
    """True if the table's head rows contain every anchor (case-insensitive).

    Checks the first 8 rows (some templates put a label — e.g. "Lecturer
    Name" — a few rows down in a mixed resources/lecturer table).
    """
    parts = []
    for i in range(min(8, len(table.rows))):
        parts.extend(cell_texts(table.rows[i]))
    head = "\n".join(parts).lower()
    return all(a.lower() in head for a in anchors)


def find_table(doc: Document, anchors: list[str], after: int = -1) -> Table | None:
    """Find the first table (with index > `after`) whose head matches all anchors.

    Default `after=-1` means consider every table starting at index 0.
    """
    tables = all_tables(doc)
    for i, t in enumerate(tables):
        if i <= after:
            continue
        if table_has_anchors(t, anchors):
            return t
    return None


def set_cell_text(cell, text: str) -> None:
    """Replace a cell's text, keeping the first paragraph's formatting."""
    text = text if text is not None else ""
    # keep the first paragraph, clear the rest
    if cell.paragraphs:
        p0 = cell.paragraphs[0]
        # remove runs after the first, then set text on the first run (or add one)
        for r in list(p0.runs)[1:]:
            r._r.getparent().remove(r._r)
        if p0.runs:
            p0.runs[0].text = text
        else:
            p0.add_run(text)
        # remove extra paragraphs
        for p in cell.paragraphs[1:]:
            p._p.getparent().remove(p._p)
    else:
        cell.add_paragraph(text)


def set_row_cells(row, values: Iterable[str]) -> None:
    """Set row cells by index. `values` maps 1:1 onto the distinct cells."""
    cells = []
    done = set()
    for c in row.cells:
        if id(c._tc) in done:
            continue
        done.add(id(c._tc))
        cells.append(c)
    for i, v in enumerate(values):
        if i < len(cells):
            set_cell_text(cells[i], v)


def clear_data_rows(table: Table, header_count: int) -> None:
    """Remove every row after the first `header_count` rows."""
    tbl = table._tbl
    trs = tbl.findall(qn('w:tr'))
    for tr in trs[header_count:]:
        tbl.remove(tr)


def add_row_like(table: Table, sample_index: int) -> "Table rows[-1]":
    """Append a row that is a deep-copy of `table.rows[sample_index]`."""
    sample = table.rows[sample_index]._tr
    new_tr = copy.deepcopy(sample)
    table._tbl.append(new_tr)
    return table.rows[-1]


def insert_rows_after(
    table: Table,
    after_index: int,
    sample_index: int,
    count: int,
) -> list:
    """Insert `count` cloned rows (from `sample_index`) immediately after
    `after_index`, in order. Returns the new Row objects."""
    sample_xml = copy.deepcopy(table.rows[sample_index]._tr)
    anchor = table.rows[after_index]._tr
    new_rows = []
    for _ in range(count):
        new_tr = copy.deepcopy(sample_xml)
        anchor.addnext(new_tr)
        anchor = new_tr
        new_rows.append(table.rows[-1])
    return new_rows


def fill_repeating_table(
    table: Table,
    header_count: int,
    sample_index: int,
    rows: list[list[str]],
) -> int:
    """Clear data rows, then add one cloned row per item and fill it.

    Returns the number of data rows written.
    """
    # capture the sample row BEFORE clearing (it may be a data row we're about to remove)
    sample_tr = table.rows[sample_index]._tr
    sample_xml = copy.deepcopy(sample_tr)
    clear_data_rows(table, header_count)
    for values in rows:
        new_tr = copy.deepcopy(sample_xml)
        table._tbl.append(new_tr)
        set_row_cells(table.rows[-1], values)
    return len(rows)
