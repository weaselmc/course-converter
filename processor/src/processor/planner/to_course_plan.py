"""Bridge the planner's TrainingPlan into the MD pipeline's CoursePlan format.

This is the "wire it into the MD development" step: the TrainingPlan (which has
the real DTWD unit data, the many-to-many unit↔LR mapping, the Learn URLs, the
session schedule, the assessments) is converted into the CoursePlan +
SessionSpec + PageSpec structures that the existing MD pipeline consumes.

The key data (units, LRs with URLs, PCs, labs, assessments) is embedded in the
PageSpec.notes field so the LLM page-converter can reference it when generating
the MD body.
"""
from __future__ import annotations

from ..models import CoursePlan, PageSpec, SessionSpec


def _lr_lines(plan) -> list[str]:
    """One line per learning resource: LR id, title, URL/ref."""
    lines = []
    for r in plan.mapping.learning_resources:
        ref = r.url or r.ref or r.title
        lines.append(f"  {r.id}: {r.title} — {ref}")
    return lines


def _at_lines(plan) -> list[str]:
    """One line per assessment task."""
    lines = []
    for a in plan.assessments:
        lines.append(f"  {a.id}: {a.title} (due {a.due}, {a.hours}h) — {a.description}")
    return lines


def _unit_lines(plan) -> list[str]:
    """One line per unit with its real title, nominal hours, and topics."""
    lines = []
    for u in plan.units:
        topics = ", ".join(u.topics) if u.topics else ""
        note = f" ({u.topic_note})" if u.topic_note else ""
        lines.append(f"  {u.code}: {u.name} [{u.nominal_hours}h] — topics: {topics}{note}")
    return lines


def training_plan_to_course_plan(plan) -> CoursePlan:
    """Convert a planner TrainingPlan into the MD pipeline's CoursePlan.

    Each TrainingPlan Session becomes one SessionSpec with a single PageSpec
    (the page notes carry the full unit/LR/PC context for the LLM to render).
    """
    q = plan.qualification
    course_title = f"{q.title} — {q.cluster}" if q.cluster else q.title
    course_code = q.code

    # Build the shared context block (units, LRs, assessments) that every page
    # can reference. This is the "wire the TrainingPlan into the MD" payload.
    context_lines = []
    if plan.units:
        context_lines.append("UNITS (real DTWD data):")
        context_lines.extend(_unit_lines(plan))
    if plan.mapping.learning_resources:
        context_lines.append("LEARNING RESOURCES (with URLs/refs):")
        context_lines.extend(_lr_lines(plan))
    if plan.assessments:
        context_lines.append("ASSESSMENT TASKS:")
        context_lines.extend(_at_lines(plan))
    context_block = "\n".join(context_lines)

    sessions: list[SessionSpec] = []
    for i, s in enumerate(plan.sessions):
        # Build the page notes: the session-specific data + the shared context.
        units_in_session = ", ".join(s.units) if s.units else ""
        elements_in_session = ", ".join(s.elements) if s.elements else ""
        resources_in_session = ", ".join(s.resources) if s.resources else ""

        # Determine which LRs apply to this session (by topic match).
        session_lrs = []
        for r in plan.mapping.learning_resources:
            # A session LR applies if the session's topic mentions the LR's topic
            # or if the session's units include a unit that maps to this LR.
            lr_topic = r.title.split(" - ")[0].strip() if " - " in r.title else r.title
            if any(lr_topic in t for t in s.resources):
                session_lrs.append(r)

        page_notes = (
            f"SESSION {s.number} (Part {s.part}, {s.hours}h, OOC {s.out_of_class_hours}h)\n"
            f"Topic: {s.topic}\n"
            f"Activities: {s.activities}\n"
            f"OOC task: {s.out_of_class}\n"
            f"Units covered: {units_in_session}\n"
            f"Elements/PCs: {elements_in_session}\n"
            f"Session LRs: {', '.join(r.id for r in session_lrs) if session_lrs else 'see shared context'}\n\n"
            f"SHARED COURSE CONTEXT:\n{context_block}"
        )

        page = PageSpec(
            file=f"session-{s.number}.md",
            title=s.topic,
            slug=f"session-{s.number}",
            type="MODULE",
            order=s.number,
            source_refs=[],
            notes=page_notes,
        )

        session = SessionSpec(
            file=f"session-{s.number}.md",
            title=f"Session {s.number} — {s.topic}",
            code=course_code,
            position=i + 2,  # position 1 is reserved for Welcome
            prerequisite="",
            assignment_group="",
            duration=str(s.hours),
            out_of_class=str(s.out_of_class_hours),
            pages=[page],
            notes=f"Part {s.part}",
        )
        sessions.append(session)

    return CoursePlan(
        course_title=course_title,
        course_code=course_code,
        cluster=q.cluster,
        start_position=2,
        sessions=sessions,
        welcome_titles=["Welcome", "How this course works", "Assessment information"],
        warnings=list(plan.notes),
    )
