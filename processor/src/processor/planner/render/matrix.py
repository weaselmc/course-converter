"""Render a TrainingPlan into the (swappable) F122A8
"Learning Resource and Assessment Mapping" matrix.

The matrix is three tables:
  1. Resource + assessment title list (LR1..LR3, AT1..AT3).
  2. The mapping grid — one row per element/performance-criterion, with a
     column per learning resource (chapter/slide) and per assessment task.
  3. Assessment conditions + comments.

The grid has a fixed 3-LR / 3-AT column set in the template; the renderer maps
whatever resources/assessments the plan carries onto those columns (extras go
blank, and if a plan has >3 of either, the overflow is folded into the last
column's text so nothing is lost).
"""
from __future__ import annotations

import copy
from docx import Document

from ..model import TrainingPlan
from . import docx_fill as df

_NS_TR = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tr'


def _fill_title_list(table, resources, assessments):
    """Table 1: LR1..LR3 titles (r0-r2), AT1..AT3 titles (r3-r5)."""
    for i, r in enumerate(table.rows):
        label = df.cell_texts(r)
        if not label:
            continue
        key = label[0].strip().lower()
        if key.startswith("learning resource") and len(r.cells) >= 2:
            idx = i  # 0,1,2 -> LR1,LR2,LR3
            if idx < len(resources):
                df.set_cell_text(r.cells[1], resources[idx].title)
        elif key.startswith("assessment task") and len(r.cells) >= 2:
            idx = i - 3  # 3,4,5 -> AT1,AT2,AT3
            if idx < len(assessments):
                df.set_cell_text(r.cells[1], assessments[idx].title)


def _lr_display(r) -> str:
    """Grid cell value for a learning resource:
    learning_path -> the Learn URL; deck -> chapter/slide; else title/id."""
    if r.url:
        return r.url
    if r.ref:
        return r.ref
    return r.title or r.id


def _map_refs(lr_refs: dict, n_lr_cols: int, resources: list) -> list[str]:
    """Fold a criterion's LR refs onto the grid columns; each shows the LR's
    URL (learning path) or chapter/slide (deck). Overflow -> last column."""
    display = {r.id: _lr_display(r) for r in resources}
    cols = [""] * n_lr_cols
    items = sorted(lr_refs.items(), key=lambda kv: kv[0])
    for i, (lr_id, _topic) in enumerate(items):
        val = display.get(lr_id, _topic)
        if i < n_lr_cols:
            cols[i] = val
        else:
            cols[-1] = (cols[-1] + " " + val).strip()
    return cols


def _map_at(at_refs: list, n_at_cols: int) -> list[str]:
    cols = [""] * n_at_cols
    for i, ref in enumerate(at_refs):
        if i < n_at_cols:
            cols[i] = ref
        else:
            cols[-1] = (cols[-1] + " " + ref).strip()
    return cols


def render_matrix(plan: TrainingPlan, template_path: str, out_path: str) -> str:
    doc = Document(template_path)
    m = plan.mapping
    resources = m.learning_resources
    assessments = m.assessment_tasks

    # ---- Table 1: resource + assessment title list -------------------------
    t = df.find_table(doc, ["Learning Resources", "Assessment Task"])
    if t is not None:
        _fill_title_list(t, resources, assessments)

    # ---- Table 2: the mapping grid -----------------------------------------
    t = df.find_table(doc, ["Element and performance criteria"])
    if t is not None:
        n_cols = len(df.cell_texts(t.rows[0]))  # e.g. 7
        # column 0 = criterion; then LR cols; then AT cols.
        # The template header r0 tells us the split: find where AT columns start.
        header = [x.lower() for x in df.cell_texts(t.rows[0])]
        at_start = n_cols
        for ci, h in enumerate(header):
            if h.startswith("at"):
                at_start = ci
                break
        n_lr = at_start - 1        # cols 1..at_start-1
        n_at = n_cols - at_start  # cols at_start..n_cols-1

        # sample data row = r2 (first element row); data rows are r2..end
        sample_xml = copy.deepcopy(t.rows[2]._tr)
        trs = t._tbl.findall(_NS_TR)
        for tr in trs[2:]:
            t._tbl.remove(tr)

        for c in m.criteria:
            new_tr = copy.deepcopy(sample_xml)
            t._tbl.append(new_tr)
            row = t.rows[-1]
            # criterion column: PC number + wording (e.g. "1.1 Plan and design ...")
            if c.pc and c.pc_text:
                label = f"{c.pc}  {c.pc_text}"
            elif c.pc:
                label = c.pc
            elif c.element:
                label = f"Element {c.element}"
            else:
                label = ""
            lr_cols = _map_refs(c.lr_refs, n_lr, resources)
            at_cols = _map_at(c.at_refs, n_at)
            df.set_row_cells(row, [label] + lr_cols + at_cols)

    # ---- Table 3: assessment conditions ------------------------------------
    t = df.find_table(doc, ["Assessment conditions", "Comments"])
    if t is not None:
        sample_xml = copy.deepcopy(t.rows[1]._tr)
        trs = t._tbl.findall(_NS_TR)
        for tr in trs[1:]:
            t._tbl.remove(tr)
        for cond, comments in m.assessment_conditions:
            new_tr = copy.deepcopy(sample_xml)
            t._tbl.append(new_tr)
            df.set_row_cells(t.rows[-1], [cond, comments])

    doc.save(out_path)
    return out_path
