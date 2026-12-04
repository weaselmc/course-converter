"""Deterministic post-processing of generated Markdown.

The LLM is guided by the prompts to produce clean, student-facing, final
content. This module is the second line of defence: it guarantees the output
is clean even if the model still emits (a) lecturer-only instruction blocks,
(b) the old LMS name "Blackboard" (the college has moved to Canvas), or
(c) bracketed template placeholders that were never filled in.

It is pure, idempotent and safe to run on every generated page + the Welcome
module before validation and packaging.
"""
from __future__ import annotations

import re

# ── Lecturer-only instructions ──────────────────────────────────────────────
# A block that starts with the "***Lecturer instruction" marker and runs to the
# next blank line / heading / end. The marker line and its trailing text are
# removed entirely (the output is student-facing and final).
_LECT_RE = re.compile(
    r"\*\*\*Lecturer instruction[^\n]*\*\*\*[^\n]*"      # the marker line
    r"(\n(?![\s\n]*#)[^\n]+)*",                          # + following non-heading lines
    re.M,
)

# ── Placeholder / template fill-in leftovers ────────────────────────────────
# The documented placeholder format the page-prompt asks the model to use, plus
# the specific TAFE template fill-ins that can survive into output.
_PLACEHOLDER_RES = [
    re.compile(r"\[Placeholder:[^\]]*\]", re.I),                       # [Placeholder: ...]
    re.compile(r"\\?\[Do something \d+\\?\]\.?", re.I),               # [Do something 1]
    re.compile(r"\\?\[face-to-face, online, blended, practical workshop\\?\]", re.I),
    re.compile(r"\\?\[insert topic or theme\\?\]", re.I),
    re.compile(r"\\?\[Unit / Single Unit Skill Set name\\?\]", re.I),
    re.compile(r"\\?\[Add links to training\.gov unit/s\\?\]", re.I),
    re.compile(r"\\?\[Add LAP Document Link here\\?\]", re.I),
]


def _collapse_blank(text: str) -> str:
    """Collapse 3+ consecutive newlines to 2 (a single blank line)."""
    return re.sub(r"\n{3,}", "\n\n", text)


def _trim_trailing_blank(text: str) -> str:
    return text.rstrip() + "\n" if text.strip() else ""


def clean_md(text: str) -> str:
    """Return a cleaned copy of `text`. Idempotent + side-effect free."""
    if not text:
        return text

    # 1. Remove lecturer-only instruction blocks.
    text = _LECT_RE.sub("", text)

    # 2. The college has moved from Blackboard to Canvas as its LMS.
    text = re.sub(r"\bBlackboard\b", "Canvas", text)

    # 3. Strip leftover placeholder / template fill-in text.
    for rx in _PLACEHOLDER_RES:
        text = rx.sub("", text)

    # 4. Clean up lines that are now just a dangling bullet or a lone "-".
    text = re.sub(r"^[ \t]*-[ \t]*$", "", text, flags=re.M)          # "- " left alone
    text = re.sub(r"^[ \t]*-\s*\.\s*$", "", text, flags=re.M)        # "- ." leftover
    # A heading immediately followed by nothing is fine; drop lines that are
    # just a period or an open bracket remnant.
    text = re.sub(r"^[ \t]*\\?\[[ \t]*\\?\][ \t]*$", "", text, flags=re.M)

    # 5. Normalise whitespace.
    text = _collapse_blank(text)
    text = _trim_trailing_blank(text)

    return text
