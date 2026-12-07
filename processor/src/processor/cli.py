"""Processor CLI — end-to-end pipeline.

    python -m processor.cli --input materials/ --output packages/course.zip \
        [--course-hint "PPT Perform Physical and Mechanical Tests, 20 x 5h"] \
        [--dry-plan]

Stages: ingest -> extract -> plan -> convert (with validation retry)
        -> validate package -> package ZIP (MD + media + context.json).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .config import settings
from .models import PipelineReport, SourceDoc, ValidationIssue


def _format_validation_failure(errors: list[ValidationIssue]) -> str:
    details = "\n".join(
        f"  {issue.file}/{issue.page} [{issue.rule}]: {issue.message}"
        for issue in errors
    )
    return f"validation failed with {len(errors)} error(s) — no package emitted:\n{details}"


def _extract_inputs(path: str | Path) -> list[SourceDoc]:
    """PDF/DOC/DOCX/PPT/PPTX/XLS/XLSX files, or a ZIP of them."""
    from .extract import ingest

    ALLOWED = (".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx")
    p = Path(path)
    if p.is_dir():
        # Recurse into subfolders (KADs are typically organised as
        # 1. LAP / 2. Preass Val / 5. Assessments / ...), but skip Archive
        # subfolders so we don't pick up stale versions.
        _SKIP = {"archive", "archived", "2022", "2023"}
        files = sorted(
            f for f in p.rglob("*")
            if f.is_file() and f.suffix.lower() in ALLOWED
            and not any(part.lower() in _SKIP for part in f.relative_to(p).parts)
        )
    elif p.suffix.lower() == ".zip":
        import zipfile

        tmp = p.parent / f".extract-{p.stem}"
        tmp.mkdir(exist_ok=True)
        with zipfile.ZipFile(p) as z:
            names = [n for n in z.namelist() if n.lower().endswith(ALLOWED)]
            if not names:
                raise ValueError("no supported files inside the ZIP (pdf/doc/docx/ppt/pptx/xls/xlsx)")
            z.extractall(tmp)
            files = sorted({
                *tmp.glob("**/*.pdf"), *tmp.glob("**/*.doc"), *tmp.glob("**/*.docx"),
                *tmp.glob("**/*.ppt"), *tmp.glob("**/*.pptx"), *tmp.glob("**/*.xls"), *tmp.glob("**/*.xlsx"),
            })
    else:
        files = [p]
    if not files:
        raise ValueError("no input documents found (pdf/doc/docx/ppt/pptx/xls/xlsx)")
    return ingest([str(f) for f in files])


def _fetch_lab_reference(urls: list[str]) -> str:
    """Safely derive a clean lab reference list from GitHub repo URLs only.

    Deliberately does NOT fetch/dump arbitrary web content (that is an
    untrusted-injection surface). For a github.com repo URL we call the
    GitHub API (structured JSON) and return just the lab filenames as a
    bounded reference list. Non-GitHub URLs are left as plain links.
    """
    import json
    import re
    import urllib.request

    def gh_api(path: str):
        req = urllib.request.Request(
            "https://api.github.com" + path,
            headers={"User-Agent": "course-converter", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    lab_lists: dict[str, list[str]] = {}
    for url in urls[:6]:
        u = url.rstrip("/").rstrip(".")
        # github.com/{owner}/{repo} with an optional /tree|/blob/{branch}/{path}
        m = re.match(
            r"https?://github\.com/([^/]+)/([^/#?]+)"
            r"(?:/(?:tree|blob)/[^/]+/(.+))?"      # /tree/<branch>/<path>
            r"(?:/(.+))?$",                          # or a bare /<path>
            u,
        )
        if not m:
            continue
        owner, repo = m.group(1), m.group(2)
        sub = (m.group(3) or m.group(4) or "").strip("/")
        # find the labs folder under the given sub-path (or default)
        try:
            entries = gh_api(f"/repos/{owner}/{repo}/contents/{sub or ''}")
            names = [e["name"] for e in entries if e.get("name", "").lower().endswith(".md")]
            if not names:  # not a folder of .md — try one level up / the Labs dir
                lab_dir = sub + "/Labs" if not sub.lower().endswith("labs") else sub
                try:
                    entries = gh_api(f"/repos/{owner}/{repo}/contents/{lab_dir}")
                    names = [e["name"] for e in entries if e.get("name", "").lower().endswith(".md")]
                except Exception:
                    names = []
            if names:
                lab_lists[url] = sorted(names)
        except Exception:
            continue
    if not lab_lists:
        return ""
    parts = []
    for url, names in lab_lists.items():
        parts.append(f"Repo {url} — {len(names)} lab instruction files:\n" + "\n".join(f"- {n}" for n in names))
    return "\n\n".join(parts)


def _lap_authoritative_data(lap_file: str) -> dict | None:
    """Parse the LAP's Word tables (deterministic) for the authoritative course
    data: objectives (session topics), mode of delivery, assessment schedule,
    session schedule, delivery period, and lecturer details.

    Returns a dict, or None if the file isn't a .docx the parser can read.
    Uses the vendored LAPDoc (tas-parser) — no LLM involved, so it's stable.
    """
    try:
        from .lap_parse import LAPDoc
    except Exception as _e:  # parser deps (lxml) missing, etc.
        print(f"[lap-parser] unavailable: {_e}", file=sys.stderr)
        return None
    if not lap_file or not str(lap_file).lower().endswith(".docx"):
        return None
    try:
        d = LAPDoc(lap_file).parse()
    except Exception as _e:
        print(f"[lap-parser] parse failed: {_e}", file=sys.stderr)
        return None

    sessions = d.sessions or []
    objectives = [s["topic"].strip() for s in sessions if s.get("topic", "").strip()]

    f2f = sum(s.get("faceToFaceHours", 0) or 0 for s in sessions)
    ooc = sum(s.get("outOfClassStudyHours", 0) or 0 for s in sessions)
    mode_parts = []
    if f2f:
        mode_parts.append("face-to-face")
    if ooc:
        mode_parts.append("out-of-class practical work")
    mode = " + ".join(mode_parts)

    assessments = []
    for a in (d.assessments or []):
        name = (a.get("assessmentTitle") or "").strip() or f"Assessment {a.get('assessmentNumber', '')}"
        assessments.append({
            "name": name,
            "due": (f"Week {a['dueWeek']}" if a.get("dueWeek") else ""),
            "weight": a.get("assessmentType", "") or "",
        })

    sessions_schedule = [
        {
            "title": (s.get("topic") or "").strip() or f"Session {s.get('sessionNumber', '')}",
            "hours": (s.get("faceToFaceHours", 0) or 0),
            "out_of_class": (s.get("outOfClassStudyHours", 0) or 0),
        }
        for s in sessions
    ]

    lap = d.lap or {}
    delivery = ""
    if lap.get("year"):
        delivery = f"{lap['year']} Semester {lap.get('semester', '')}".replace("None", "").strip()

    lect = (d.lecturers or [{}])[0]
    result = {
        "objectives": objectives[:10],
        "mode": mode,
        "assessments": assessments[:10],
        "sessions": sessions_schedule,
        "delivery": delivery,
        "lecturer_name": lect.get("lecturerName", "") or "",
        "lecturer_email": lect.get("email", "") or "",
        "lecturer_contact": lect.get("phone", "") or lect.get("contact", "") or "",
        "campus": lect.get("campus", "") or lect.get("room", "") or "",
    }
    got = sum(1 for k in ("objectives", "assessments", "lecturer_name", "delivery", "sessions") if result[k])
    print(f"[lap-parser] {got}/5 fields: {len(objectives)} objectives, {len(assessments)} assessments, "
          f"{len(sessions_schedule)} sessions, lecturer={result['lecturer_name'] or '—'}", file=sys.stderr)
    return result


def run_pipeline(
    input_path: str,
    output_zip: str,
    course_hint: str = "",
    course_context: str = "",
    course_urls: list[str] | str = "",
    dry_plan: bool = False,
    lap_filename: str = "",
    staff_photo: str = "",
    planner_name: str = "",
) -> PipelineReport:
    # Merge course_context into course_hint if provided (backwards compat)
    if course_context and not course_hint:
        course_hint = course_context

    # Split the operator context into (notes, urls). Notes = free text with the
    # URLs stripped out (so it's pure prose); urls = the further-reading links.
    import re
    raw_context = (course_hint or "").strip()
    context_urls: list[str] = re.findall(r"https?://[^\s)\"']+", raw_context)
    # Also include explicit course_urls if provided (legacy param)
    if isinstance(course_urls, str):
        for u in re.findall(r"https?://[^\s)\"']+", course_urls):
            if u not in context_urls:
                context_urls.append(u)
    elif isinstance(course_urls, list):
        for u in course_urls:
            if u not in context_urls:
                context_urls.append(u)
    # Notes = context with the URL tokens removed (bounded untrusted data)
    operator_notes = re.sub(r"https?://[^\s)\"']+", "", raw_context)
    operator_notes = re.sub(r"\s{2,}", " ", operator_notes).strip()

    # Safe lab reference (GitHub repo URLs only — clean filenames, no HTML)
    lab_reference = ""
    if context_urls:
        lab_reference = _fetch_lab_reference(context_urls)
        if lab_reference:
            print(f"[lab-ref] derived {len(lab_reference)} chars of clean lab reference", file=sys.stderr)

    started = datetime.now(timezone.utc).isoformat()
    # Fresh LLM call log for this run (captured into the report for the archive).
    try:
        from .convert import clear_llm_log
        clear_llm_log()
    except Exception:
        pass
    docs = _extract_inputs(input_path)
    print(f"[1/5] ingested {len(docs)} document(s)", file=sys.stderr)
    for d in docs:
        print(f"      {d.filename}: {len(d.sections)} sections, {len(d.images)} images ({d.extraction})", file=sys.stderr)

    # LAP is the authoritative overarching source and must be present.
    # If the operator explicitly supplied a LAP (dedicated slot), prefer that
    # exact document; otherwise auto-detect by filename/content.
    from .convert import detect_lap
    lap = None
    if lap_filename:
        lap = next((d for d in docs if d.filename == lap_filename), None)
        if lap is None:
            lap = next((d for d in docs if lap_filename.lower().endswith(d.filename.lower())), None)
    if lap is None:
        lap = detect_lap(docs)
    if lap is None:
        raise ValueError(
            "No Learning & Assessment Plan (LAP) found in the document set. "
            "A LAP is required to provide the overarching course information "
            "(course title, units, delivery period, assessment schedule). "
            "Add the LAP file (e.g. 'Learning and Assessment Plan (F122A14).docx') to the upload and retry."
        )
    print(f"[lap] authoritative source: {lap.filename}", file=sys.stderr)

    # Parse ALL LAPS (deterministic) BEFORE planning, so the LLM is grounded in
    # the authoritative session list + unit codes + assessments — including
    # shifted/combined units when multiple LAPS are present (units moved between
    # qualifications or two units delivered together). Without this the LLM
    # invents the session count and unit codes (the bug that produced 7 sessions
    # with PPT_ codes for an ICTNWK557 course).
    from .lap_merge import build_merged, merged_to_skeleton_block
    _mc = build_merged(docs, str(input_path), designated_lap=lap.filename)
    _lap_skeleton = merged_to_skeleton_block(_mc)
    # Keep a flat `lap_data` dict for the Welcome page + downstream consumers.
    _lap_data = {
        "sessions": _mc.sessions,
        "units": _mc.units,
        "assessments": _mc.assessments,
        "delivery": _mc.delivery,
        "lecturer_name": _mc.lecturers[0]["name"] if _mc.lecturers else "",
        "lecturer_email": _mc.lecturers[0].get("email", "") if _mc.lecturers else "",
        "campus": _mc.campuses[0] if _mc.campuses else "",
        "shifted_units": _mc.shifted_units,
        "combined_sessions": _mc.combined_sessions,
        "notes": _mc.notes,
        "is_multi_lap": _mc.is_multi_lap,
    }
    if _mc.is_multi_lap:
        print(f"[lap] MULTI-LAP: {len(_mc.laps)} LAPS merged -> {len(_mc.sessions)} sessions", file=sys.stderr)
        for su in _mc.shifted_units:
            print(f"      shifted: {su['code']} ({su['from']} -> {su['to']})", file=sys.stderr)
    print(f"[lap] structure for LLM: {len(_mc.sessions)} sessions, "
          f"{len(_mc.units)} units, {len(_mc.assessments)} assessments",
          file=sys.stderr)

    if dry_plan:
        if planner_name:
            import importlib
            mod = importlib.import_module(f".planner.data.{planner_name}", package=__package__)
            fn = getattr(mod, planner_name, None)
            if fn is None:
                raise ValueError(f"planner '{planner_name}' has no callable with that name")
            training_plan = fn()
            from .planner.to_course_plan import training_plan_to_course_plan
            plan = training_plan_to_course_plan(training_plan)
        else:
            from .convert import plan_course
            plan = plan_course(docs, operator_notes, context_urls, lab_reference, lap.filename, lap_data=_lap_data, lap_skeleton=_lap_skeleton)
        print(f"[2/5] DRY PLAN (no conversion) — {len(plan.sessions)} session(s):", file=sys.stderr)
        for s in plan.sessions:
            print(f"      {s.file}: {s.title} (pos {s.position}) — {len(s.pages)} pages", file=sys.stderr)
            for p in s.pages:
                print(f"        {p.order}. [{p.type}] {p.title}", file=sys.stderr)
        return PipelineReport(
            course=plan.course_title, model=settings.openai_deployment,
            prompt_version=f"{__version__}/{started}", started=started,
            finished=datetime.now(timezone.utc).isoformat(),
            docs=[d.filename for d in docs],
        )

    from .convert import plan_course, convert_page, PageConversionError
    from .package import build_package
    from .validate import validate_package
    from .config import settings as st

    print("[2/5] planning course ...", file=sys.stderr)
    if planner_name:
        # Load the TrainingPlan from the planner module + bridge to CoursePlan.
        import importlib
        mod = importlib.import_module(f".planner.data.{planner_name}", package=__package__)
        fn = getattr(mod, planner_name, None)
        if fn is None:
            raise ValueError(f"planner '{planner_name}' has no callable with that name")
        training_plan = fn()
        from .planner.to_course_plan import training_plan_to_course_plan
        plan = training_plan_to_course_plan(training_plan)
        print(f"      [planner] {planner_name}: {len(plan.sessions)} sessions, {len(plan.units) if hasattr(plan, 'units') else 'n/a'} units", file=sys.stderr)
    else:
        plan = plan_course(docs, operator_notes, context_urls, lab_reference, lap.filename, lap_data=_lap_data, lap_skeleton=_lap_skeleton)
    for w in plan.warnings:
        print(f"      warning: {w}", file=sys.stderr)

    # The Welcome module owns position 1. If the planner already reserved it
    # (first session at position >= 2) we keep its numbering; otherwise shift
    # every session back by one so Session 1 lands at position 2.
    _first_pos = int(plan.sessions[0].position) if plan.sessions else 1
    if _first_pos < 2:
        for s in plan.sessions:
            try:
                s.position = int(s.position) + 1
            except (TypeError, ValueError):
                pass
        print(f"      welcome at position 1; sessions shifted to 2..{len(plan.sessions)+1}", file=sys.stderr)
    else:
        print(f"      welcome at position 1; sessions already start at {_first_pos}", file=sys.stderr)

    media_manifest = sorted({i.suggested_name for i in d.images for d in docs})
    pages_by_file: dict[str, list[str]] = {}
    retries = 0

    print(f"[3/5] converting {sum(len(s.pages) for s in plan.sessions)} pages ...", file=sys.stderr)
    from .session_md import build_session_md

    # --- Knowledge repository (RAG): ingest the learning materials + scrape the
    # provided URLs in depth, so content generation retrieves context-specific
    # detail instead of writing from a truncated digest.
    from .knowledge_repo import build_repo
    from .url_scrape import scrape_many
    unit_by_doc = {d.filename: (_mc.units[0] if _mc.units else "") for d in docs}
    _repo = build_repo(docs, unit_by_doc=unit_by_doc, name=plan.course_title or "course")
    # Scrape the operator-supplied URLs (in depth) and fold them into the repo.
    if context_urls:
        _scraped = scrape_many(list(context_urls))
        _ok = sum(1 for r in _scraped if r.ok)
        for r in _scraped:
            if r.ok and r.text:
                _repo.add_text(r.text, source=r.url, heading=r.title, kind="url",
                               unit_hint=(_mc.units[0] if _mc.units else ""))
        print(f"[knowledge] repo: {_repo.stats()['chunks']} chunks; scraped {_ok}/{len(_scraped)} URLs", file=sys.stderr)
    else:
        print(f"[knowledge] repo: {_repo.stats()['chunks']} chunks (no URLs to scrape)", file=sys.stderr)

    for i, s in enumerate(plan.sessions):
        blocks = []
        # When a planner is driving the course, generate session MD deterministically
        # from the TrainingPlan (no LLM boilerplate, no welcome repetition).
        if planner_name and training_plan is not None and i < len(training_plan.sessions):
            tp_session = training_plan.sessions[i]
            md = build_session_md(training_plan, tp_session, position=int(s.position))
            blocks.append(md)
            pages_by_file[s.file] = blocks
            print(f"      {s.file} (deterministic)", file=sys.stderr)
            continue
        for p in s.pages:
            md, n = convert_page(plan, s, p, docs, media_manifest,
                                operator_notes=operator_notes, context_urls=context_urls,
                                lab_reference=lab_reference, lap_filename=lap.filename,
                                knowledge_repo=_repo)
            retries += n
            blocks.append(md)
            print(f"      {s.file} #{p.order} [{p.type}] {p.title}  (retries: {n})", file=sys.stderr)
        pages_by_file[s.file] = blocks

    workdir = Path(output_zip).parent / f".validate-{Path(output_zip).stem}"
    workdir.mkdir(parents=True, exist_ok=True)

    # --- Build the Welcome module (position 1) from the TAFE template ---
    from .welcome import build_welcome
    from pathlib import Path as _P
    import os as _os
    def _find_template_dir():
        """Locate templates/welcome across local-dev and Azure-deploy layouts."""
        cands = []
        env = _os.environ.get("WELCOME_TEMPLATE_DIR")
        if env:
            cands.append(_P(env))
        cands.append(_P.cwd() / "templates" / "welcome")
        try:
            parents = _P(__file__).resolve().parents
        except Exception:
            parents = []
        for i in range(min(6, len(parents))):
            cands.append(parents[i] / "templates" / "welcome")
        for c in cands:
            try:
                if c.exists() and (c / "Home.md").exists():
                    return c
            except Exception:
                continue
        return None
    _tpl = _find_template_dir()
    # Staff photo: use ONLY the standalone-provided photo — the explicitly
    # uploaded one, or the first lecturer's declared photo. Do NOT auto-detect
    # an image from the documents: that picks up logos/diagrams, not the
    # lecturer's headshot. (If there are several lecturers, the photo is
    # attributed to the first; the rest get the placeholder headshot.)
    _photo = staff_photo or ""
    if not _photo and planner_name and training_plan is not None:
        _lects = training_plan.all_lecturers()
        if _lects:
            _photo = getattr(_lects[0], "photo", "") or ""
    # Course further-reading links for the Welcome page (only external URLs).
    welcome_links = [u for u in context_urls if not u.startswith("http://localhost")]

    # Deterministic cleanup pass (strip lecturer instructions, Blackboard→Canvas,
    # remove unfilled placeholders) so the output is student-ready regardless of
    # what the LLM emitted.
    from .postprocess import clean_md

    # Extract learning objectives from the KADs (via LLM) for the Welcome Home page.
    # Seed from the MERGED LAP data first (authoritative for multi-LAP courses);
    # the single-LAP parse below only fills the gaps the merge didn't cover.
    learning_objectives: list[str] = []
    mode_of_delivery = ""
    assessment_schedule: list[dict] = list(_lap_data.get("assessments") or [])
    delivery_period = _lap_data.get("delivery") or ""
    campus = _lap_data.get("campus") or ""
    lecturer_name = _lap_data.get("lecturer_name") or ""
    lecturer_email = _lap_data.get("lecturer_email") or ""
    lecturer_contact = ""
    # 1. PRIMARY — deterministic parse of the LAP's Word tables (authoritative).
    # Objectives / mode / lecturer contact come from the primary LAP (the merge
    # doesn't extract those); the session schedule comes from the MERGED data so
    # multi-LAP courses show the full union of sessions on the Welcome Home page.
    _parser_sessions: list[dict] = _lap_data.get("sessions") or []
    lap_file = str(Path(input_path) / lap.filename)
    _lap = _lap_authoritative_data(lap_file)
    if _lap:
        learning_objectives = _lap["objectives"]
        mode_of_delivery = _lap["mode"]
        assessment_schedule = assessment_schedule or _lap["assessments"]
        delivery_period = delivery_period or _lap["delivery"]
        campus = campus or _lap["campus"]
        lecturer_name = lecturer_name or _lap["lecturer_name"]
        lecturer_email = lecturer_email or _lap["lecturer_email"]
        lecturer_contact = _lap["lecturer_contact"]

    # 2. FALLBACK — LLM extraction, only for the fields the parser left empty.
    if not (learning_objectives and assessment_schedule):
        try:
            from .convert import _client as _get_client
            import re as _re
            sample_parts = []
            def _doc_text(doc, limit):
                parts = []
                for s in getattr(doc, "sections", []):
                    t = getattr(s, "text", "") or ""
                    if t:
                        parts.append(t)
                    if sum(len(p) for p in parts) >= limit:
                        break
                return "\n".join(parts)[:limit]
            ordered = [d for d in docs if d is lap] + [d for d in docs if d is not lap]
            for d in ordered[:5]:
                text = _doc_text(d, 3000)
                if text:
                    sample_parts.append(text)
            sample = "\n\n---\n\n".join(sample_parts)[:15000]
            if sample:
                _c = _get_client()
                _extract_system = "You extract structured course details from VET documents. Respond with valid JSON only."
                _extract_user = (
                    f"From these course documents, extract the following. Be accurate; if a field is not present, use an empty string or empty list.\n"
                    f"1. objectives: 4-8 short learning objective phrases (verb-first, e.g. 'Configure user permissions in Azure AD')\n"
                    f"2. mode_of_delivery: e.g. 'face-to-face, online, blended, practical workshop' — the most accurate from the document\n"
                    f"3. assessment_schedule: list of {{name, due, weight}} for each assessment (name = assessment title, due = 'Week N' or a date, weight = '% or pass mark')\n"
                    f"4. delivery_period: e.g. 'March–June 2027'\n"
                    f"5. campus: delivery location / campus / room\n"
                    f"6. lecturer_name: the lecturer/tutor name\n"
                    f"7. lecturer_email: the lecturer email address (empty if none)\n"
                    f"8. lecturer_contact: phone or other contact (empty if none)\n\n"
                    f"Return JSON: {{\"objectives\":[\"...\"],\"mode_of_delivery\":\"...\",\"assessment_schedule\":[{{\"name\":\"...\",\"due\":\"...\",\"weight\":\"...\"}}],\"delivery_period\":\"...\",\"campus\":\"...\",\"lecturer_name\":\"...\",\"lecturer_email\":\"...\",\"lecturer_contact\":\"...\"}}\n\n"
                    f"Documents:\n{sample}"
                )
                _resp = _c.chat.completions.create(
                    model=settings.openai_deployment,
                    messages=[
                        {"role": "system", "content": _extract_system},
                        {"role": "user", "content": _extract_user},
                    ],
                    max_tokens=1200,
                    temperature=0.1,
                )
                import json as _json
                _raw = _resp.choices[0].message.content or ""
                try:
                    from .convert import record_llm_call
                    record_llm_call("extract", _extract_system, _extract_user, _raw, settings.openai_deployment)
                except Exception:
                    pass
                _m = _re.search(r"\{.*\}", _raw, _re.S)
                if _m:
                    _data = _json.loads(_m.group())
                    learning_objectives = learning_objectives or _data.get("objectives", [])[:8]
                    mode_of_delivery = mode_of_delivery or _data.get("mode_of_delivery", "")
                    assessment_schedule = assessment_schedule or _data.get("assessment_schedule", [])[:10]
                    delivery_period = delivery_period or _data.get("delivery_period", "")
                    campus = campus or _data.get("campus", "")
                    lecturer_name = lecturer_name or _data.get("lecturer_name", "")
                    lecturer_email = lecturer_email or _data.get("lecturer_email", "")
                    lecturer_contact = lecturer_contact or _data.get("lecturer_contact", "")
                    print(f"[welcome] LLM fallback: {len(learning_objectives)} objectives, {len(assessment_schedule)} assessments, mode={mode_of_delivery}", file=sys.stderr)
        except Exception as _e:
            print(f"[welcome] LLM fallback skipped: {_e}", file=sys.stderr)

    # Build the session schedule for the Welcome Home page.
    # Prefer the LAP parser's sessions (real topic + hours); fall back to the plan.
    sessions_schedule = []
    if _parser_sessions:
        sessions_schedule = [
            {"title": s["title"], "hours": s["hours"], "out_of_class": s["out_of_class"]}
            for s in _parser_sessions
        ]
    else:
        for _s in sorted(plan.sessions, key=lambda x: int(x.position) if str(x.position).isdigit() else 99):
            sessions_schedule.append({
                "title": _s.title,
                "hours": _s.duration or "3",
                "out_of_class": _s.out_of_class or "",
            })

    # Build the multi-lecturer list. The standalone-provided photo is attributed
    # to the FIRST lecturer; the rest get the placeholder headshot.
    _lecturers_list: list[dict] = []
    if planner_name and training_plan is not None:
        for _i, _lec in enumerate(training_plan.all_lecturers()):
            _lecturers_list.append({
                "name": _lec.name or "",
                "email": _lec.email or "",
                "contact": _lec.phone or _lec.contact_times or "",
                "photo": _photo if _i == 0 else "",
            })
    if not _lecturers_list and (lecturer_name or lecturer_email):
        _lecturers_list.append({
            "name": lecturer_name or "Lecturer",
            "email": lecturer_email or "",
            "contact": lecturer_contact or "",
            "photo": _photo,
        })

    # --- DescriptionAgent: write the course description from the merged
    # structure (+ knowledge repo). States the shifted/combined units
    # explicitly. Falls back to a deterministic composition if the LLM is
    # unavailable, so the Welcome page is never empty.
    from .description_agent import describe_course
    _course_description = describe_course(
        _mc,
        course_title=plan.course_title or "",
        knowledge_repo=_repo,
    )
    print(f"[description] {len(_course_description)} chars "
          f"({'multi-LAP shift stated' if _mc.shifted_units else 'single-LAP'})",
          file=sys.stderr)

    # --- AssessmentAgent: write the Assessment Information page from the
    # schedule (+ knowledge repo for criteria/rubric). Falls back to a
    # deterministic composition if the LLM is unavailable.
    from .assessment_agent import describe_assessments
    _assessment_page = describe_assessments(
        _mc.assessments,
        knowledge_repo=_repo,
        course_title=plan.course_title or "",
    )
    print(f"[assessment] {len(_assessment_page)} chars, "
          f"{len(_mc.assessments)} assessments", file=sys.stderr)

    if _tpl.exists():
        welcome_md, welcome_media = build_welcome(
            template_dir=_tpl,
            course_title=plan.course_title,
            units=plan.units if hasattr(plan, "units") else [],
            delivery_period=delivery_period,
            lap_filename=lap.filename,
            staff_photo=_photo,
            course_links=welcome_links,
            learning_objectives=learning_objectives,
            mode_of_delivery=mode_of_delivery,
            assessment_schedule=assessment_schedule,
            sessions_schedule=sessions_schedule,
            campus=campus,
            lecturers=_lecturers_list,
            lecturer_name=lecturer_name,
            lecturer_email=lecturer_email,
            lecturer_contact=lecturer_contact,
            course_description=_course_description,
            assessment_page=_assessment_page,
        )
        (workdir / "welcome.md").write_text(clean_md(welcome_md), encoding="utf-8")
        print(f"[welcome] built welcome.md ({len(welcome_md):,} bytes, photo={'yes' if _photo else 'placeholder'})", file=sys.stderr)
    else:
        print("[welcome] WARNING: templates/welcome/ not found — skipping welcome module", file=sys.stderr)

    session_by_file = {s.file: s for s in plan.sessions}
    for idx, (fname, blocks) in enumerate(pages_by_file.items(), 1):
        s = session_by_file.get(fname)
        title = (s.title if s and s.title else fname.replace(".md", "").replace("-", " ").replace("_", " ").title())
        code = (s.code if s and s.code else "TBC")
        pos = (s.position if s and int(s.position) > 0 else idx)
        _body = "\n\n".join(clean_md(b) for b in blocks)
        (workdir / fname).write_text(
            f"<!-- CANVAS_MODULE_START -->\nMODULE_TITLE: {title}\nMODULE_CODE: {code}\nMODULE_POSITION: {pos}\n<!-- CANVAS_MODULE_END -->\n\n"
            + _body,
            encoding="utf-8",
        )
    media_dir = workdir / "media"
    media_dir.mkdir(exist_ok=True)
    seen = set()
    for img in (d.images for d in docs):
        for i in img:
            if i.suggested_name not in seen:
                seen.add(i.suggested_name)
                (media_dir / i.suggested_name).write_bytes(i.blob)

    # Pull the static Welcome media (Student Support images, placeholder headshot)
    # into the package so the welcome.md media references resolve.
    _tpl_media = _tpl / "media" if "_tpl" in dir() else None
    if _tpl_media and _tpl_media.exists():
        for mf in sorted(_tpl_media.iterdir()):
            if mf.is_file() and mf.name not in seen:
                (media_dir / mf.name).write_bytes(mf.read_bytes())
                seen.add(mf.name)

    # The Welcome Lecturer Info page may reference the uploaded staff photo.
    # Copy it into the workdir media so the reference resolves + validates.
    if _photo:
        _photo_src = None
        _photo_candidates = [Path(input_path)]
        _p_parent = Path(input_path).parent
        for _sub in ("Pages/media", "media", "Pages"):
            _c = _p_parent / _sub
            if _c.exists():
                _photo_candidates.append(_c)
        for _dir in _photo_candidates:
            for c in _dir.rglob("*"):
                if c.is_file() and c.name == _photo:
                    _photo_src = c
                    break
            if _photo_src:
                break
        if _photo_src is not None and _photo not in seen:
            (media_dir / _photo).write_bytes(_photo_src.read_bytes())
            seen.add(_photo)
        elif _photo_src is None:
            print(f"[photo] WARNING: staff photo '{_photo}' not found near {input_path}", file=sys.stderr)

    # The LAP page links to the uploaded LAP as a document — copy it into media/
    # under the slug 'LAP.docx' (no spaces) so the link resolves + validates.
    if lap is not None:
        if "LAP.docx" not in seen:
            _src = None
            for c in Path(input_path).glob(lap.filename):
                _src = c
                break
            if _src is None:
                for c in Path(input_path).rglob("*"):
                    if c.is_file() and c.name == lap.filename:
                        _src = c
                        break
            if _src is not None:
                (media_dir / "LAP.docx").write_bytes(_src.read_bytes())
                seen.add("LAP.docx")
            else:
                print(f"[lap] WARNING: could not locate {lap.filename} to copy into media/", file=sys.stderr)

    print("[4/5] validating package ...", file=sys.stderr)
    issues = validate_package(workdir, media_dir)
    errors = [i for i in issues if i.severity == "error"]
    for i in issues:
        print(f"      [{i.severity}] {i.file}/{i.page} {i.rule}: {i.message}", file=sys.stderr)
    if errors:
        raise ValueError(_format_validation_failure(errors))

    import shutil

    from .convert import llm_log as _llm_log
    report = PipelineReport(
        course=plan.course_title,
        model=settings.openai_deployment,
        prompt_version=f"{__version__}/{started}",
        started=started,
        finished=datetime.now(timezone.utc).isoformat(),
        docs=[d.filename for d in docs],
        files=sorted(pages_by_file.keys()),
        media=sorted(seen),
        issues=issues,
        retries=retries,
        llm_log=_llm_log(),
    )
    # Assemble the deterministic extras: the Welcome module + its media + LAP doc.
    extra_files: dict[str, str] = {}
    extra_media: dict[str, bytes] = {}
    _wmd = workdir / "welcome.md"
    if _wmd.exists():
        extra_files["welcome.md"] = _wmd.read_text(encoding="utf-8")
    if "_tpl" in dir() and _tpl and (_tpl / "media").exists():
        for mf in sorted((_tpl / "media").iterdir()):
            if mf.is_file():
                extra_media[mf.name] = mf.read_bytes()
    if lap is not None and "LAP.docx" not in extra_media:
        _lap_src = None
        for _c in (Path(input_path).glob(lap.filename), Path(input_path).rglob("*")):
            for _c2 in _c:
                if _c2.is_file() and _c2.name == lap.filename:
                    _lap_src = _c2
                    break
            if _lap_src:
                break
        if _lap_src is not None:
            # Save under a slug (no spaces) so the welcome.md media link resolves.
            extra_media["LAP.docx"] = _lap_src.read_bytes()
    if _photo and _photo not in extra_media:
        _sp_src = None
        _sp_candidates = [Path(input_path)]
        # Also search sibling media folders (the staff photo often lives in
        # Pages/media/ or media/ next to the KADs folder).
        _parent = Path(input_path).parent
        for _sub in ("Pages/media", "media", "Pages"):
            _c = _parent / _sub
            if _c.exists():
                _sp_candidates.append(_c)
        for _dir in _sp_candidates:
            for c in _dir.rglob("*"):
                if c.is_file() and c.name == _photo:
                    _sp_src = c
                    break
            if _sp_src:
                break
        if _sp_src is not None:
            extra_media[_photo] = _sp_src.read_bytes()

    out = build_package(plan, pages_by_file, [i for d in docs for i in d.images], output_zip, report.to_dict(),
                        extra_files=extra_files, extra_media=extra_media)

    # --- ValidatorAgent: cross-check the package against the merged
    # structure (session count, unit codes, boilerplate placement,
    # assessment completeness, description page, shifted/combined units).
    # Saves validation_report.json + .md into the workdir before it's
    # cleaned up, then prints a summary to stderr.
    from .validator_agent import run_validation
    _val_report = run_validation(workdir, _mc, course_title=plan.course_title or "")
    # Copy the validation reports into the package (so the operator can
    # review the gaps).
    _rebuild = False
    for _vr in ["validation_report.json", "validation_report.md"]:
        _vr_src = workdir / _vr
        if _vr_src.exists():
            extra_files[_vr] = _vr_src.read_text(encoding="utf-8")
            _rebuild = True
    if _rebuild:
        out = build_package(plan, pages_by_file, [i for d in docs for i in d.images], output_zip, report.to_dict(),
                            extra_files=extra_files, extra_media=extra_media)

    shutil.rmtree(workdir, ignore_errors=True)
    print(f"[5/5] package written: {out} ({out.stat().st_size:,} bytes)", file=sys.stderr)
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="course-converter processor")
    ap.add_argument("--input", required=True, help="folder or ZIP with pdf/docx/pptx")
    ap.add_argument("--output", default="packages/course.zip")
    ap.add_argument("--course-hint", default="", help="course title/shape hint for the planner")
    ap.add_argument("--course-urls", default="", help="further-reading URLs (newline/comma separated)")
    ap.add_argument("--dry-plan", action="store_true", help="stop after the course plan (no page conversion)")
    ap.add_argument("--planner", default="", help="use a planner data module (e.g. 'industry_project') instead of LLM planning")
    args = ap.parse_args()

    try:
        report = run_pipeline(
            args.input, args.output,
            course_hint=args.course_hint,
            course_urls=args.course_urls,
            dry_plan=args.dry_plan,
            planner_name=args.planner,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(report.to_dict(), indent=2))


if __name__ == "__main__":
    main()
