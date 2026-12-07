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
    assessment_schedule: list[dict] | None = None,
    sessions_schedule: list[dict] | None = None,
    campus: str = "",
    lecturer_name: str = "",
    lecturer_email: str = "",
    lecturer_contact: str = "",
    lecturers: list[dict] | None = None,
    course_description: str = "",
    assessment_page: str = "",
) -> tuple[str, list[str]]:
    """Build welcome.md. Returns (markdown, media_files_needed).

    media_files_needed lists the media/ filenames the welcome.md references,
    so the package builder can include them.

    learning_objectives: list of 3-8 short phrases (e.g. "Configure user
      permissions in Azure AD") — fills the "You will learn how to:" section.
    mode_of_delivery: e.g. "face-to-face, online" — fills the Mode of delivery line.
    assessment_schedule: list of {name, due, weight} — fills the Assessment page.
    sessions_schedule: list of {title, hours, out_of_class} — Home-page schedule table.
    campus: delivery location string.
    lecturer_name/email/contact: lecturer details for the Home + Lecturer Info pages.
    """
    tdir = Path(template_dir)
    units = units or []
    course_links = course_links or []
    media_needed: list[str] = []

    # Normalise the lecturer list (multi-lecturer aware). If the caller passed
    # an explicit list use it; otherwise fall back to the single lecturer fields.
    # The standalone photo is attributed to the first lecturer; the rest use the
    # placeholder headshot.
    if lecturers:
        _lects = list(lecturers)
    elif lecturer_name or lecturer_email:
        _lects = [{"name": lecturer_name or "Lecturer", "email": lecturer_email,
                   "contact": lecturer_contact, "photo": staff_photo}]
    else:
        _lects = []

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

            # Append delivery details + units + session schedule before "Course Navigation".
            inject = ""
            # Delivery / lecturer block.
            det = []
            if delivery_period:
                det.append(f"**Delivery period:** {delivery_period}")
            if campus:
                det.append(f"**Campus / Room:** {campus}")
            if _lects:
                _names = ", ".join((_lec.get("name") or "Lecturer") for _lec in _lects)
                _primary = _lects[0]
                _extra = ""
                if _primary.get("email"):
                    _extra += f" — [{_primary['email']}](mailto:{_primary['email']})"
                if _primary.get("contact"):
                    _extra += f" ({_primary['contact']})"
                _label = "Lecturers" if len(_lects) > 1 else "Lecturer"
                det.append(f"**{_label}:** {_names}{_extra}")
            if det:
                inject += "\n" + "\n".join(det) + "\n"
            # Units in this course.
            if units:
                ul = "\n".join(
                    f"- **{u.get('code', '')}**: {u.get('name', '')}"
                    + (f" ([training.gov]({u['link']}))" if u.get("link") else "")
                    for u in units
                )
                inject += f"\n### Units in this course\n\n{ul}\n"
            # Session schedule table (with out-of-class labs noted).
            if sessions_schedule:
                rows = []
                for i, s in enumerate(sessions_schedule, 1):
                    ooc = s.get("out_of_class") or "—"
                    ooc_md = f"**{ooc}**" if ooc != "—" else "—"
                    rows.append(f"| {i} | {s.get('hours', '3')} | {s.get('title', '')} | {ooc_md} |")
                tbl = (
                    "\n### Session schedule\n\n"
                    "| Session | Hours | Topic | Out-of-class labs |\n"
                    "|---|---|---|---|\n"
                    + "\n".join(rows)
                    + "\n\n> **Note:** Most labs are completed **out of class hours** — "
                      "plan your time accordingly. See each session for the lab duration and submission instructions.\n"
                )
                inject += tbl
            if "## Course Navigation" in body:
                body = body.replace("## Course Navigation", inject + "\n---\n\n## Course Navigation")
            elif inject:
                body = body + inject

        # LAP page: link to the uploaded LAP document (slugged to avoid spaces).
        if spec["slug"] == "welcome-learning-and-assessment-plan" and lap_filename:
            lap_link = f"[Download the Learning and Assessment Plan ({lap_filename})](media/LAP.docx)"
            body = body.replace("\\[Add LAP Document Link here\\]", lap_link)
            body = body.replace("[Add LAP Document Link here]", lap_link)

        # Assessment page: use the AssessmentAgent's generated page when
        # provided; otherwise fall back to the template + schedule table.
        if spec["slug"] == "welcome-assessment-information":
            if assessment_page.strip():
                body = "## Assessment Information\n\n" + assessment_page.strip() + "\n"
            elif assessment_schedule:
                rows = [
                    f"| {a.get('name', '')} | {a.get('due', '')} | {a.get('weight', '')} |"
                    for a in assessment_schedule
                ]
                new_table = (
                    "| Assessment | Due date / week | Weight / pass mark |\n"
                    "|---|---|---|\n" + "\n".join(rows)
                )
                body = re.sub(
                    r"\|[^\n]*\|\n\|[-| ]*\|\n(\|[^\n]*\|\n?)+",
                    new_table,
                    body,
                    count=1,
                )

        # Lecturer Info: one block per lecturer. The first uses the standalone
        # photo (if provided); the rest use the placeholder headshot.
        if spec["slug"] == "welcome-lecturer-information":
            blocks = []
            for _lec in _lects:
                _name = _lec.get("name") or "Lecturer"
                _photo = _lec.get("photo") or ""
                _photo_src = f"media/{_photo}" if _photo else "media/lecturer-headshot-placeholder.png"
                _email_line = f"\n\n**Email:** {_lec['email']}" if _lec.get("email") else ""
                _phone_line = f"\n\n**Phone:** {_lec['contact']}" if _lec.get("contact") else ""
                blocks.append(
                    f"### {_name}\n\n"
                    f"![Lecturer]({_photo_src})\n"
                    f"{_email_line}{_phone_line}\n"
                )
            new_block = "".join(blocks)
            # Match from the first "### " heading to the copyright notice (---).
            # This captures all placeholder blocks in one shot.
            body = re.sub(
                r"###.*?(?=\n---|\n©)",
                new_block,
                body,
                count=1,
                flags=re.S,
            )
            # Also remove the [Placeholder: ...] line + lecturer instruction.
            body = re.sub(r"\\?\[Placeholder:.*?\]\\?\n", "", body)
            body = re.sub(r"\*\*\*Lecturer instruction\*\*\*.*?\n\n", "", body, flags=re.S)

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

    # Insert the course description as page 2 (right after the Home/Wallace page),
    # so the student sees the course overview + the shifted/combined-unit story
    # before the detailed pages. Renumber the remaining pages to keep order valid.
    if course_description.strip():
        desc_body = "## About this course\n\n" + course_description.strip() + "\n"
        desc_block = (
            "<!-- CANVAS_PAGE_START -->\n"
            "PAGE_TITLE: About this course\n"
            "PAGE_SLUG: about-this-course\n"
            "PAGE_TYPE: MODULE\n"
            "PAGE_ORDER: 2\n"
            "<!-- CANVAS_PAGE_END -->\n\n"
            + desc_body
        )
        pages_md.insert(1, desc_block)
        # Bump the order of every page after index 1 by one (Home stays 1,
        # description is 2, the rest shift up).
        for idx in range(2, len(pages_md)):
            pages_md[idx] = re.sub(r"PAGE_ORDER: \d+", "PAGE_ORDER: " + str(idx + 1), pages_md[idx], count=1)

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
