"""Render a TrainingPlan into the (swappable) F122A14 Learning & Assessment Plan.

Each target table is located by its header anchor text, so a reissued template
works as long as the labels stay recognisable.
"""
from __future__ import annotations

import copy
from docx import Document

from ..model import TrainingPlan
from . import docx_fill as df


def _set_kv(table, label, value):
    """In a 2-col key/value table, set the value cell for the row whose first
    cell starts with `label`."""
    for row in table.rows:
        texts = df.cell_texts(row)
        if texts and texts[0].strip().lower().startswith(label.lower()):
            if len(texts) >= 2:
                df.set_cell_text(row.cells[1], value)
            return True
    return False


def _set_row(table, row_idx, values):
    df.set_row_cells(table.rows[row_idx], values)


def render_lap(plan: TrainingPlan, template_path: str, out_path: str) -> str:
    doc = Document(template_path)
    q = plan.qualification

    # ---- Table: Qualification (2-col key/value) ----------------------------
    t = df.find_table(doc, ["Qualification national code and title"])
    if t is not None:
        df.set_cell_text(t.rows[0].cells[1], f"{q.code} - {q.title}".strip(" -"))
        if _set_kv(t, "Delivery period", q.delivery_period):
            pass
        if _set_kv(t, "Cluster name", q.cluster):
            pass
        # location + mode often live in the units table below

    # ---- Table: Units (header / unit rows / note / location / mode) --------
    t = df.find_table(doc, ["National code", "Name of unit"])
    if t is not None:
        # layout: r0 header, r1 sample unit row, r2 note, r3 location, r4 mode
        sample_xml = copy.deepcopy(t.rows[1]._tr)
        # remove the placeholder unit row
        t._tbl.remove(t.rows[1]._tr)
        # insert one row per unit right after the header (r0)
        anchor = t.rows[0]._tr
        for u in plan.units:
            new_tr = copy.deepcopy(sample_xml)
            anchor.addnext(new_tr)
            anchor = new_tr
        # fill each unit row
        for i, u in enumerate(plan.units):
            df.set_row_cells(t.rows[1 + i], [u.code, u.name])
        # the note / location / mode rows shift down by (len(units)-1)
        offset = len(plan.units) - 1
        # locate them by label now that rows shifted
        for row in t.rows:
            texts = df.cell_texts(row)
            if texts and texts[0].strip().lower().startswith("delivery location"):
                if len(texts) >= 2:
                    df.set_cell_text(row.cells[1], q.location)
            elif texts and texts[0].strip().lower().startswith("mode of delivery"):
                # set the mode text in the second cell
                if len(row.cells) >= 2:
                    df.set_cell_text(row.cells[1], q.mode)

    # ---- Table: Resources + Lecturer ---------------------------------------
    t = df.find_table(doc, ["Lecturer Name", "Phone", "Email"])
    if t is not None:
        # student / college supply rows (label + value in one cell)
        for row in t.rows:
            text = row.cells[0].text.strip()
            if text.lower().startswith("student to supply"):
                df.set_cell_text(row.cells[0], f"Student to supply: {plan.resources.student_supply}")
            elif text.lower().startswith("college to supply"):
                df.set_cell_text(row.cells[0], f"College to supply: {plan.resources.college_supply}")
        # lecturer data row = the row right after the "Lecturer Name:" header
        for i, row in enumerate(t.rows):
            texts = df.cell_texts(row)
            if texts and texts[0].strip().lower().startswith("lecturer name"):
                df.set_row_cells(t.rows[i + 1], [
                    plan.lecturer.name, plan.lecturer.phone, plan.lecturer.email,
                    plan.lecturer.contact_times, plan.lecturer.campus,
                ])
                break

    # ---- Table: Assessment summary (repeating) -----------------------------
    t = df.find_table(doc, ["Assessment task", "Due date"])
    if t is not None:
        sample_xml = copy.deepcopy(t.rows[1]._tr)
        # remove all data rows (r1..)
        trs = t._tbl.findall('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tr')
        for tr in trs[1:]:
            t._tbl.remove(tr)
        for a in plan.assessments:
            new_tr = copy.deepcopy(sample_xml)
            t._tbl.append(new_tr)
            df.set_row_cells(t.rows[-1], [
                f"Assessment {a.id}" if a.id.startswith("AT") else a.id,
                f"{a.title}\n\n{a.description}".strip(),
                a.due,
                a.hours,
            ])

    # ---- Table: Sessions (repeating, 7 cols) -------------------------------
    t = df.find_table(doc, ["Sessions", "Element", "Learning resources"])
    if t is not None:
        # header rows = r0 (merged) + r1 (sub-header). Data sample = r2.
        sample_xml = copy.deepcopy(t.rows[2]._tr)
        trs = t._tbl.findall('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tr')
        for tr in trs[2:]:
            t._tbl.remove(tr)
        for s in plan.sessions:
            new_tr = copy.deepcopy(sample_xml)
            t._tbl.append(new_tr)
            df.set_row_cells(t.rows[-1], [
                str(s.number), str(s.hours),
                " ".join(s.elements),
                s.topic,
                "; ".join(s.resources),
                s.out_of_class,
                str(s.out_of_class_hours) if s.out_of_class_hours else "",
            ])
        # total row
        new_tr = copy.deepcopy(sample_xml)
        t._tbl.append(new_tr)
        total_in = plan.total_session_hours()
        total_ooc = plan.total_out_of_class_hours()
        df.set_row_cells(t.rows[-1], [
            "Total Hours", str(total_in), "", "", "", "Total out of class", str(total_ooc),
        ])

    doc.save(out_path)
    return out_path
