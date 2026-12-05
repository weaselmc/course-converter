"""Deterministic session MD generation from the TrainingPlan.

Replaces the LLM page-conversion for sessions: the session content is
generated directly from the TrainingPlan data (topic, units, LRs with URLs,
labs with durations, assessments). This eliminates the boilerplate-repetition
bug (the LLM was dumping Welcome/policy text into every session) and gives
precise control over what appears on each page.

Each session produces:
  - OVERVIEW page: learning objectives, learning resources (with URLs),
    labs (OOC + duration), assessment tasks, submission instructions.
  - LAB_SETUP page (if the session has labs): lab list with durations +
    links to the lab repo.
"""
from __future__ import annotations

import re
from pathlib import Path

from .planner.model import TrainingPlan, Session, Unit, LearningResource


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _overview_page(plan: TrainingPlan, s: Session, order: int) -> str:
    """Generate the OVERVIEW page for a session."""
    units_in_session = [u for u in plan.units if u.code in s.units]
    lrs = [r for r in plan.mapping.learning_resources
           if any(r.id in crit.lr_refs for crit in plan.mapping.criteria
                  if crit.unit in s.units)]

    lines = [f"## {s.topic}"]
    lines.append("")
    lines.append(f"This session covers **{s.hours} hours** of structured learning "
                 f"({s.out_of_class_hours}h of out-of-class lab work).")
    lines.append("")

    # Learning objectives (from the session activities + units)
    if s.activities:
        lines.append("### What you'll do in this session")
        lines.append("")
        lines.append(s.activities)
        lines.append("")

    # Units covered (with real DTWD data)
    if units_in_session:
        lines.append("### Units of competency")
        lines.append("")
        for u in units_in_session:
            url = f" ([training.gov]({u.training_url}))" if u.training_url else ""
            lines.append(f"- **{u.code}**: {u.name}{url}")
        lines.append("")

    # Learning resources (with URLs)
    if lrs:
        lines.append("### Learning resources")
        lines.append("")
        for r in lrs:
            if r.url:
                lines.append(f"- [{r.title}]({r.url})")
            else:
                lines.append(f"- {r.title}")
        lines.append("")

    # Labs (OOC + duration)
    if s.out_of_class:
        lines.append("### Out-of-class labs")
        lines.append("")
        lines.append(f"Complete the following labs **out of class hours**: {s.out_of_class}.")
        lines.append("")
        lines.append(f"Budget approximately **{s.out_of_class_hours} hour(s)** for the lab work in this session. "
                     "Submit your completed lab work through Canvas by the due date.")
        lines.append("")

    # Assessment tasks (for this session)
    session_ats = [a for a in plan.assessments
                   if any(u in a.covers for u in s.units) or a.id in ("AT1", "AT2")]
    if session_ats:
        lines.append("### Assessment")
        lines.append("")
        for a in session_ats:
            lines.append(f"- **{a.id} — {a.title}** (due {a.due}, {a.hours}h): {a.description}")
        lines.append("")
        lines.append("Submit all assessment work through **Canvas**. Refer to the "
                     "Assessment Information page in the Welcome module for full details.")
        lines.append("")

    # Navigation
    lines.append("### Navigation")
    lines.append("")
    lines.append("This session is part of a structured learning sequence. "
                 "Complete the labs and submit your work before moving to the next session.")
    lines.append("")
    lines.append("[← Back to the course home](welcome)")
    lines.append("")

    return (
        f"<!-- CANVAS_PAGE_START -->\n"
        f"PAGE_TITLE: {s.topic}\n"
        f"PAGE_SLUG: {_slug(s.topic)}\n"
        f"PAGE_TYPE: OVERVIEW\n"
        f"PAGE_ORDER: {order}\n"
        f"<!-- CANVAS_PAGE_END -->\n\n"
        + "\n".join(lines)
    )


def _lab_setup_page(plan: TrainingPlan, s: Session, order: int) -> str:
    """Generate the LAB_SETUP page (lab list + durations + repo links)."""
    lrs = [r for r in plan.mapping.learning_resources
           if any(r.id in crit.lr_refs for crit in plan.mapping.criteria
                  if crit.unit in s.units)]

    lines = [f"## Lab Setup — {s.topic}"]
    lines.append("")
    lines.append("Complete the following labs **out of class hours** before the next session.")
    lines.append("")

    # Lab list with durations
    lines.append("### Labs for this session")
    lines.append("")
    lines.append(f"**{s.out_of_class}**")
    lines.append("")
    lines.append(f"Budget approximately **{s.out_of_class_hours} hour(s)** for this lab work.")
    lines.append("")

    # Lab repo links
    if lrs:
        lines.append("### Lab resources")
        lines.append("")
        for r in lrs:
            if r.url:
                lines.append(f"- [{r.title}]({r.url})")
            else:
                lines.append(f"- {r.title}")
        lines.append("")

    # Submission instructions
    lines.append("### Submission")
    lines.append("")
    lines.append("Once you have completed the labs, submit your work through **Canvas**. "
                 "Ensure all required deliverables are included in your submission.")
    lines.append("")
    lines.append("[← Back to session overview](#)")
    lines.append("")

    return (
        f"<!-- CANVAS_PAGE_START -->\n"
        f"PAGE_TITLE: Lab Setup\n"
        f"PAGE_SLUG: {_slug(s.topic)}-lab-setup\n"
        f"PAGE_TYPE: LAB_SETUP\n"
        f"PAGE_ORDER: {order}\n"
        f"<!-- CANVAS_PAGE_END -->\n\n"
        + "\n".join(lines)
    )


def build_session_md(plan: TrainingPlan, s: Session, position: int) -> str:
    """Build the session page blocks from the TrainingPlan.

    NOTE: does NOT include a CANVAS_MODULE block — build_package prepends the
    module header from the SessionSpec (title, code, position, duration).
    """
    pages = []
    order = 1
    pages.append(_overview_page(plan, s, order))
    order += 1
    if s.out_of_class:
        pages.append(_lab_setup_page(plan, s, order))
        order += 1
    return "\n\n".join(pages) + "\n"
