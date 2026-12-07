"""DescriptionAgent — writes the course description from the merged structure.

A focused LLM agent (part of the deterministic-orchestrator "crew") whose only
job is to write the student-facing course description that appears on the
Welcome page. It takes:

  * the MergedCourse (from lap_merge) — the authoritative structure: course
    title, units, sessions, assessments, delivery period, lecturers, and —
    critically — the shifted/combined units + combined sessions, and
  * a KnowledgeRepo (optional) — the course materials + scraped URLs, so the
    description can reference real content (labs, project scenarios, tools).

Its output is a single Canvas page block (or a markdown paragraph) that the
orchestrator drops into the Welcome module. The agent is *required* to state
the shifted/combined units explicitly — that's the whole point of the multi-LAP
merge, and it's the thing the flat single-LAP path never told the student.

Design:
  * One LLM call (small, focused prompt) — cheap + fast + testable.
  * Strict grounding: only facts from the merged structure + repo. No invented
    units, dates, or assessments.
  * Fallback: if the LLM is unavailable or returns nothing, a deterministic
    description is composed from the merged structure (so the Welcome page is
    never empty).
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass

from .lap_merge import MergedCourse


def _deterministic_description(mc: MergedCourse) -> str:
    """A deterministic fallback description (no LLM) composed from the merge.

    Guarantees the Welcome page always has a description, even if the LLM call
    fails. It states the shifted/combined units explicitly.
    """
    parts: list[str] = []
    title = mc.laps[0] if mc.laps else "This course"
    if mc.units:
        parts.append(
            f"This course delivers the unit(s) **{', '.join(mc.units)}** "
            f"across {len(mc.sessions)} structured sessions."
        )
    else:
        parts.append(f"This course runs across {len(mc.sessions)} structured sessions.")
    if mc.delivery:
        parts.append(f"Delivery: {mc.delivery}.")
    if mc.lecturers:
        names = ", ".join(l.get("name", "") for l in mc.lecturers if l.get("name"))
        if names:
            parts.append(f"Taught by {names}.")
    if mc.shifted_units:
        shift_bits = []
        for su in mc.shifted_units:
            shift_bits.append(
                f"**{su['code']}** (normally part of {su['from']}) is combined into this "
                f"{su['to']} delivery"
            )
        parts.append(
            "A note on the unit mix: " + "; ".join(shift_bits) + ". They are taught "
            "together because their practical work overlaps in this delivery."
        )
    if mc.combined_sessions:
        titles = ", ".join(c["title"] for c in mc.combined_sessions)
        parts.append(f"Combined sessions (content from more than one plan): {titles}.")
    if mc.assessments:
        names = ", ".join(a.get("name", "") for a in mc.assessments if a.get("name"))
        if names:
            parts.append(f"Assessment is by {names}.")
    if mc.campuses:
        parts.append(f"Campus: {', '.join(mc.campuses)}.")
    return " ".join(parts)


def _build_prompt(mc: MergedCourse, repo_context: str) -> tuple[str, str]:
    """Build the system + user prompt for the description LLM call."""
    system = (
        "You are a TAFE (Western Australia) course writer. You write the "
        "student-facing course description that appears on the Welcome page. "
        "Tone: warm, practical, clear — a student should understand what they'll "
        "learn and why the units are grouped the way they are. No academic "
        "jargon, no invented facts. You are given the AUTHORITATIVE merged "
        "structure (from one or more Learning & Assessment Plans) and a "
        "knowledge-repo excerpt. Use ONLY facts present in those. "
        "If shifted or combined units are listed, you MUST state them explicitly "
        "and explain why they are delivered together. Output Markdown only — a "
        "short intro (2-4 sentences), then a '## What you'll cover' section "
        "(bullet the main themes from the session schedule), then a "
        "'## How you'll be assessed' section (from the assessment schedule), "
        "and, only if there are shifted/combined units, a "
        "'## A note on the units in this course' section."
    )
    # Compact structure summary for the prompt.
    struct = {
        "course_units": mc.units,
        "session_count": len(mc.sessions),
        "session_themes": [s.get("title", "") for s in mc.sessions[:24]],
        "assessments": [a.get("name", "") for a in mc.assessments],
        "delivery": mc.delivery,
        "lecturers": [l.get("name", "") for l in mc.lecturers],
        "campuses": mc.campuses,
        "shifted_units": mc.shifted_units,
        "combined_sessions": [c["title"] for c in mc.combined_sessions],
        "laps": mc.laps,
    }
    user = (
        "Write the course description now.\n\n"
        "AUTHORITATIVE STRUCTURE (from the merged Learning & Assessment Plan(s)):\n"
        + json.dumps(struct, indent=2, ensure_ascii=False)
        + "\n\n"
        + (f"KNOWLEDGE REPOSITORY EXCERPT (real course content you may reference):\n{repo_context}\n\n" if repo_context else "")
        + "Remember: state shifted/combined units explicitly if present. Markdown only."
    )
    return system, user


def describe_course(
    mc: MergedCourse,
    course_title: str = "",
    knowledge_repo=None,
    max_tokens: int = 700,
    temperature: float = 0.3,
) -> str:
    """Produce the course description (Markdown).

    Tries the LLM first; falls back to a deterministic composition if the LLM
    is unavailable or returns empty. Never returns an empty string.
    """
    repo_context = ""
    if knowledge_repo is not None:
        try:
            repo_context = knowledge_repo.context_block(
                " ".join(mc.units + [mc.delivery]), top_k=4
            )[:4000]
        except Exception:
            repo_context = ""

    system, user = _build_prompt(mc, repo_context)

    llm_out = ""
    try:
        from .convert import _chat, record_llm_call
        from .config import settings
        llm_out = _chat(system, user, max_tokens=max_tokens, role="description").strip()
    except Exception as e:  # noqa: BLE001 — fall back to deterministic
        print(f"[description] LLM unavailable ({type(e).__name__}); using deterministic fallback", file=sys.stderr)

    # Basic sanity: if the LLM output is empty or looks like an error, fall back.
    if not llm_out or len(llm_out) < 80:
        return _deterministic_description(mc)
    # Strip any H1 headings (Canvas page contract forbids # — must use ##).
    import re
    llm_out = re.sub(r"^# (?!#)", "## ", llm_out, flags=re.MULTILINE)
    # Ensure the shifted/combined units are present (the whole point). If the
    # LLM dropped them, append a deterministic note so they're not lost.
    if mc.shifted_units and not any(su["code"] in llm_out for su in mc.shifted_units):
        shift_bits = "; ".join(
            f"{su['code']} (normally {su['from']}) is combined into this {su['to']} delivery"
            for su in mc.shifted_units
        )
        llm_out += (
            "\n\n## A note on the units in this course\n"
            f"{shift_bits}. They are taught together because their practical work overlaps "
            "in this delivery."
        )
    return llm_out
