"""AssessmentAgent — writes the Assessment Information page from the schedule.

The agent that turns the assessment schedule (from the merged LAP) + the
knowledge repo (KADs, marking guides, project briefs) into a full, detailed
"Assessment Information" page for the Welcome module.

It takes:
  * the assessment schedule — a list of dicts: name, due, weight, criteria (if
    present in the LAP), and
  * a KnowledgeRepo (optional) — the course materials, retrieved per-assessment
    as evidence for the criteria/rubric.

and writes a full page:
  1. An overview (1-2 sentences: how assessment works in this course).
  2. A summary table (assessment name, due date, weight).
  3. For each assessment: a section with description, due date + weight,
     submission requirements (via Canvas), assessment criteria (from the KADs
     if available), and resubmission policy.

Design:
  * One LLM call (focused prompt) — cheap, testable.
  * Grounded: only facts from the schedule + repo. No invented dates, weights,
    or criteria.
  * Falls back to a deterministic page (summary table + generic per-assessment
    sections) if the LLM is unavailable — the page is never empty.
  * Output is a Canvas page body (Markdown); the orchestrator adds the
    CANVAS_PAGE markers.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass


def _deterministic_page(assessments: list[dict], course_title: str = "") -> str:
    """A deterministic fallback (no LLM) composed from the schedule."""
    parts: list[str] = []
    parts.append(
        f"This course is assessed through {len(assessments)} assessment"
        + ("s" if len(assessments) != 1 else "")
        + (" in " + course_title if course_title else "")
        + ". All submissions are made through Canvas. See each section below "
        "for due dates, weights, and submission requirements."
    )
    # Summary table.
    parts.append("## Assessment summary\n")
    parts.append("| Assessment | Due | Weight |")
    parts.append("|---|---|---|")
    for a in assessments:
        name = a.get("name", "Assessment")
        due = a.get("due", "TBC")
        weight = a.get("weight", "TBC")
        parts.append(f"| {name} | {due} | {weight} |")
    parts.append("")
    # Per-assessment sections.
    for a in assessments:
        name = a.get("name", "Assessment")
        parts.append(f"## {name}\n")
        parts.append(f"**Due:** {a.get('due', 'TBC')}  ")
        parts.append(f"**Weight:** {a.get('weight', 'TBC')}\n")
        criteria = a.get("criteria", "")
        if criteria:
            parts.append(f"**Assessment criteria:** {criteria}\n")
        parts.append(
            "**Submission:** Submit through Canvas by the due date. "
            "File naming: follow the convention stated in the KAD. "
            "Late submissions: see the Course Policies page for the late-"
            "submission and resubmission policy.\n"
        )
    return "\n".join(parts)


def _build_prompt(assessments: list[dict], repo_context: str,
                  course_title: str = "") -> tuple[str, str]:
    """Build the system + user prompt for the assessment LLM call."""
    system = (
        "You are a TAFE (Western Australia) course writer. You write the "
        "'Assessment Information' page for the Welcome module of a Canvas "
        "course. The page must be detailed, student-facing, and practical. "
        "Structure it as: (1) a 1-2 sentence overview of how assessment works "
        "in this course; (2) a '## Assessment summary' section with a Markdown "
        "table (columns: Assessment, Due, Weight); (3) one '## <Assessment "
        "name>' section per assessment, each containing: a 2-3 sentence "
        "description of what the student submits, the due date + weight, "
        "submission requirements (via Canvas, file format, naming convention), "
        "the assessment criteria or rubric (from the evidence, if available), "
        "and the resubmission/late-submission policy. Use ONLY facts present "
        "in the schedule and the evidence. Do not invent dates, weights, "
        "criteria, or file formats that are not given. Markdown only."
    )
    user_parts = [
        f"Course: {course_title or '(unnamed)'}",
        f"Assessment schedule (from the Learning & Assessment Plan):",
        json.dumps(assessments, indent=2, ensure_ascii=False),
    ]
    if repo_context:
        user_parts.append(
            f"EVIDENCE (retrieved from the course materials — use for criteria, "
            f"rubric, submission requirements):\n{repo_context}"
        )
    user_parts.append(
        "Write the Assessment Information page now. Markdown only. "
        "If an assessment has no criteria in the evidence, say: "
        "Criteria are detailed in the KAD - see the KAD for the full "
        "marking guide. Do not invent criteria."
    )
    return system, "\n\n".join(user_parts)


def describe_assessments(
    assessments: list[dict],
    knowledge_repo=None,
    course_title: str = "",
    max_tokens: int = 1200,
    temperature: float = 0.3,
) -> str:
    """Produce the Assessment Information page body (Markdown).

    Tries the LLM first; falls back to a deterministic composition if the LLM
    is unavailable or returns empty. Never returns an empty string.
    """
    if not assessments:
        return (
            "Assessment details for this course will be published in the "
            "Learning and Assessment Plan. Check the LAP page for the full "
            "assessment schedule, due dates, and submission requirements."
        )

    repo_context = ""
    if knowledge_repo is not None:
        try:
            query = " ".join(
                a.get("name", "") + " " + a.get("criteria", "")
                for a in assessments
            )
            repo_context = knowledge_repo.context_block(query, top_k=5)[:5000]
        except Exception:
            repo_context = ""

    system, user = _build_prompt(assessments, repo_context, course_title)

    llm_out = ""
    try:
        from .convert import _chat
        llm_out = _chat(system, user, max_tokens=max_tokens,
                        role="assessment").strip()
    except Exception as e:  # noqa: BLE001
        print(f"[assessment] LLM unavailable ({type(e).__name__}); using "
              f"deterministic fallback", file=sys.stderr)

    if not llm_out or len(llm_out) < 100:
        return _deterministic_page(assessments, course_title)
    # Strip any H1 headings (the Canvas page contract forbids # — must use ##).
    import re
    llm_out = re.sub(r"^# (?!#)", "## ", llm_out, flags=re.MULTILINE)
    return llm_out
