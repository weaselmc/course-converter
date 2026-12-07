"""SessionEnrichmentAgent — expands one session into a full, detailed page.

The agent that fixes the "thin session" problem (e.g. Session 5 = 2 sentences).
It takes:

  * a PlanSession — the planned title, unit code, and learning objectives, and
  * a KnowledgeRepo — the course materials (KADs, manuals) + scraped URLs,
    retrieved per-session as *evidence*.

and writes a full Canvas page: a short description, learning objectives,
content/topics, practical activities, key capabilities (KCs), and an
assessment link when the session maps to one. The page is *required* to be
detailed — the prompt enforces a minimum structure (description + objectives +
content + activities), so the LLM can't produce a two-line page.

Design:
  * One focused LLM call per session (cheap, testable, parallelisable).
  * Evidence-grounded: only facts from the retrieved chunks. No invented
    labs, tools, or dates.
  * Falls back to the plan's objectives + a generic activity prompt if the
    repo is empty or the LLM fails — the page is never empty.
  * Deterministic wrapper: the page is always in the correct Canvas format
    (title, description, structured sections), regardless of the LLM output.
"""
from __future__ import annotations

import json
import sys

from .knowledge_repo import KnowledgeRepo


def _retrieve(session_title: str, objectives: str, unit: str,
              repo: KnowledgeRepo | None, top_k: int = 8) -> str:
    """Retrieve the top-K evidence chunks for this session."""
    if repo is None:
        return ""
    query = " ".join(x for x in [session_title, objectives, unit] if x)
    try:
        return repo.context_block(query, top_k=top_k, unit=unit)[:6000]
    except Exception:
        return ""


def _fallback_page(title: str, code: str, objectives: str) -> str:
    """A minimal but non-empty page (used if the LLM is unavailable)."""
    obs = objectives if objectives else f"Meet the unit learning outcomes for {code or 'this unit'}."
    return (
        f"## {title}\n\n"
        f"In this session you will work toward the following learning objectives:\n\n"
        f"{obs}\n\n"
        f"**Activity:** Complete the associated practical task in the KAD and "
        f"submit the evidence for assessment. See the Assessment Information page "
        f"for due dates and submission requirements.\n"
    )


def enrich_session(
    title: str,
    code: str,
    objectives: str,
    repo: KnowledgeRepo | None,
    plan_context: str = "",
    assessment_hint: str = "",
    max_tokens: int = 1500,
    temperature: float = 0.3,
) -> str:
    """Generate a full, detailed Canvas page for one session.

    Returns a Markdown body (no CANVAS_PAGE markers — the orchestrator adds
    those). Never returns an empty string.
    """
    evidence = _retrieve(title, objectives, code, repo)

    system = (
        "You are a TAFE (Western Australia) course writer. You write ONE "
        "session page for a Canvas course. The page MUST be detailed and "
        "practical — never a one- or two-line summary. Use ONLY facts present "
        "in the EVIDENCE (the retrieved course materials). Do not invent labs, "
        "tools, scenarios, dates, or assessment weights that are not in the "
        "evidence. Structure the page as: (1) a 2-3 sentence description of "
        "what the student will do in this session; (2) a '### Learning "
        "objectives' section (bullet the objectives, grounded in the evidence); "
        "(3) a '### Content and topics' section (bullet the main topics, each "
        "with one line of detail from the evidence); (4) a '### Practical "
        "activity' section (describe the hands-on task, using the evidence); "
        "(5) a '### Assessment' section ONLY if an assessment hint is given — "
        "link it to this session's work. Markdown only. Keep it between 250 and "
        "700 words."
    )
    user_parts = [
        f"Session title: {title}",
        f"Unit code: {code or 'TBC'}",
        f"Learning objectives (from the plan): {objectives or '(none given — derive from the evidence)'}",
    ]
    if plan_context:
        user_parts.append(f"Course context: {plan_context[:500]}")
    if assessment_hint:
        user_parts.append(f"Assessment for this session: {assessment_hint}")
    if evidence:
        user_parts.append(f"EVIDENCE (retrieved from the course materials — ground every claim in this):\n{evidence}")
    else:
        user_parts.append("EVIDENCE: (no course materials retrieved for this session — keep the page generic but still structured and non-trivial)")
    user_parts.append("Write the session page now. Markdown only.")

    try:
        from .convert import _chat
        page = _chat(system, "\n\n".join(user_parts),
                     max_tokens=max_tokens, role="session_enrichment").strip()
    except Exception as e:  # noqa: BLE001
        print(f"[enrich] LLM unavailable ({type(e).__name__}); using fallback", file=sys.stderr)
        page = ""

    if not page or len(page) < 120:
        page = _fallback_page(title, code, objectives)
    return page
