"""Welcome-section generation.

The Welcome module (position 1) is built deterministically from the
templates/welcome/ directory (the TAFE Welcome pages) plus dynamic fills:

  - course title / units / delivery period (from the LAP),
  - the LAP document link,
  - the lecturer/staff photo (if supplied),
  - the course's further-reading links (SC-300, training.gov, Microsoft Learn).

This is deliberately NOT LLM-generated: the Welcome pages are mostly static
TAFE house content, and deterministic assembly is faster and cannot drift.
"""
from __future__ import annotations

import re
from pathlib import Path

# Page order + (title, slug, type) for the Welcome module.
# 'file' is the template file (relative to templates/welcome/).
# Slugs are prefixed with 'welcome-' so they can never collide with
# slugs the LLM picks for session pages (the validator enforces global
# slug uniqueness across all modules in the package).
WELCOME_PAGES = [
    {"file": "Home.md", "title": "Welcome", "slug": "welcome", "type": "OVERVIEW", "order": 1},
    {"file": "Learning and Assessment Plan (LAP).md", "title": "Learning and Assessment Plan",
     "slug": "welcome-learning-and-assessment-plan", "type": "MODULE", "order": 2},
    {"file": "Assessment Information.md", "title": "Assessment Information",
     "slug": "welcome-assessment-information", "type": "MODULE", "order": 3},
    {"file": "Course Policies.md", "title": "Course Policies",
     "slug": "welcome-course-policies", "type": "MODULE", "order": 4},
    {"file": "Lecturer Information.md", "title": "Lecturer Information",
     "slug": "welcome-lecturer-information", "type": "MODULE", "order": 5},
    {"file": "Student Support.md", "title": "Student Support",
     "slug": "welcome-student-support", "type": "MODULE", "order": 6},
    {"file": "Learning Support Form.md", "title": "Learning Support Form",
     "slug": "welcome-learning-support-form", "type": "MODULE", "order": 7},
]


def _clean_template_page(md: str) -> str:
    """Strip the Canvas-export header comment and the H1 (page body must start at H2)."""
    # Remove the leading "Exported ... from ..." comment line.
    md = re.sub(r"^\s*<!--\s*Exported.*?-->\s*", "", md, flags=re.S)
    # The templates already use H2 (## ...) for the first heading; keep as-is.
    return md.strip()


def build_welcome(
    template_dir: str | Path,
    course_title: str = "",
    units: list[dict] | None = None,
    delivery_period: str = "",
    lap_filename: str = "",
    staff_photo: str = "",
    course_links: list[str] | None = None,
    learning_objectives: list[str] | None = None,
    mode_of_delivery: str = "",
) -> tuple[str, list[str]]:
    """Build welcome.md. Returns (markdown, media_files_needed).

    media_files_needed lists the media/ filenames the welcome.md references,
    so the package builder can include them.

    learning_objectives: list of 3-8 short phrases (e.g. "Configure user
      permissions in Azure AD") — fills the "You will learn how to:" section.
    mode_of_delivery: e.g. "face-to-face, online" — fills the Mode of delivery line.
    """
    tdir = Path(template_dir)
    units = units or []
    course_links = course_links or []
    media_needed: list[str] = []

    # Build the training.gov / Microsoft Learn link block for the Home page.
    links_block = ""
    if course_links:
        links_block = "\n\n### Course links\n\n" + "\n".join(f"- {u}" for u in course_links) + "\n"

    # Build a units list for the Home page (from the LAP).
    units_block = ""
    if units:
        ul = "\n".join(
            f"- **{u.get('code', '')}**: {u.get('name', '')}"
            + (f" ([training.gov]({u['link']}))" if u.get("link") else "")
            for u in units
        )
        units_block = "\n\n### Units in this course\n\n" + ul + "\n"

    pages_md: list[str] = []
    for spec in WELCOME_PAGES:
        fpath = tdir / spec["file"]
        if not fpath.exists():
            continue
        body = _clean_template_page(fpath.read_text(encoding="utf-8"))

        # --- Dynamic fills (per page) ---
        # Home: fill the unit name + add course links + units.
        # The templates escape brackets as \[...\] (a literal backslash before each bracket).
        if spec["slug"] == "welcome":
            body = body.replace("\\[Unit / Single Unit Skill Set name\\]", course_title or "this course")
            body = body.replace("[Unit / Single Unit Skill Set name]", course_title or "this course")
            body = body.replace(
                "This course focuses on \\[insert topic or theme\\].",
                f"This course focuses on {course_title or 'the unit of competency'} and its associated assessment.",
            )
            body = body.replace("\\[insert topic or theme\\]", course_title or "the unit of competency")

            # Fill the "You will learn how to:" section from the KADs.
            if learning_objectives:
                obj_list = "\n".join(f"- {o}." for o in learning_objectives)
                # Replace the placeholder block (3 items with blank lines between)
                # with the real objectives.
                body = re.sub(
                    r"(You will learn how to:)(?:\s*\n(?:-\s*\\?\[.*?\\?\]\.?\s*\n?)+)",
                    r"\1\n\n" + obj_list,
                    body,
                    flags=re.S,
                )
            # Fill the Mode of delivery.
            if mode_of_delivery:
                body = body.replace("\\[face-to-face, online, blended, practical workshop\\]", mode_of_delivery)
                body = body.replace("[face-to-face, online, blended, practical workshop]", mode_of_delivery)
            # Replace the training.gov placeholder with the actual links.
            if course_links:
                link_list = "\n".join(f"- {u}" for u in course_links)
                body = body.replace("\\[Add links to training.gov unit/s\\]", link_list)
                body = body.replace("[Add links to training.gov unit/s]", link_list)

            # Append units + course links block just before "Course Navigation".
            inject = ""
            if units:
                ul = "\n".join(
                    f"- **{u.get('code', '')}**: {u.get('name', '')}"
                    + (f" ([training.gov]({u['link']}))" if u.get("link") else "")
                    for u in units
                )
                inject += f"\n### Units in this course\n\n{ul}\n"
            if "## Course Navigation" in body:
                body = body.replace("## Course Navigation", inject + "\n---\n\n## Course Navigation")
            elif inject:
                body = body + inject

        # LAP page: link to the uploaded LAP document (slugged to avoid spaces).
        if spec["slug"] == "welcome-learning-and-assessment-plan" and lap_filename:
            lap_link = f"[Download the Learning and Assessment Plan ({lap_filename})](media/LAP.docx)"
            body = body.replace("\\[Add LAP Document Link here\\]", lap_link)
            body = body.replace("[Add LAP Document Link here]", lap_link)

        # Lecturer Info: swap the placeholder headshot for the staff photo.
        if spec["slug"] == "welcome-lecturer-information" and staff_photo:
            body = body.replace(
                "media/lecturer-headshot-placeholder.png",
                f"media/{staff_photo}",
            )

        # Collect any media/ references for the package.
        for m in re.findall(r"media/([A-Za-z0-9._\-]+)", body):
            if m not in media_needed:
                media_needed.append(m)

        pages_md.append(
            f"<!-- CANVAS_PAGE_START -->\n"
            f"PAGE_TITLE: {spec['title']}\n"
            f"PAGE_SLUG: {spec['slug']}\n"
            f"PAGE_TYPE: {spec['type']}\n"
            f"PAGE_ORDER: {spec['order']}\n"
            f"<!-- CANVAS_PAGE_END -->\n\n"
            + body
        )

    welcome_md = (
        "<!-- CANVAS_MODULE_START -->\n"
        "MODULE_TITLE: Welcome\n"
        "MODULE_CODE: WELCOME\n"
        "MODULE_POSITION: 1\n"
        "<!-- CANVAS_MODULE_END -->\n\n"
        + "\n\n".join(pages_md)
        + "\n"
    )
    return welcome_md, media_needed
