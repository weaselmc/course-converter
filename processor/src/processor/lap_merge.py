"""Multi-LAP structure merge.

When a course is delivered from *more than one* Learning & Assessment Plan —
typically because units have been shifted between qualifications or two units
have been combined into one delivery — no single LAP is the whole truth. This
module detects every LAP in an upload, parses each one's authoritative
structure (session schedule, unit codes, assessments), and merges them into a
single course skeleton that:

  * unions the session schedules (deduped by topic, order preserved),
  * collects every unit code across the LAPS,
  * flags *shifted* units (a unit that belongs to a different qualification
    than the host course — the "moved here" case) and *combined* units
    (two units delivered together in one session block),
  * preserves every assessment, lecturer, and delivery period.

The output is a deterministic skeleton (no LLM) that feeds both the planning
prompt (so the LLM conforms to the merged structure) and the course
description (so the shifted/combined-unit story is told explicitly).
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .models import SourceDoc


@dataclass
class LapStructure:
    """The parsed authoritative structure of a single LAP."""
    filename: str
    sessions: list[dict] = field(default_factory=list)     # [{title, hours, out_of_class}]
    units: list[str] = field(default_factory=list)         # unit codes, e.g. ICTNWK557
    assessments: list[dict] = field(default_factory=list)  # [{name, due, weight}]
    delivery: str = ""
    lecturer_name: str = ""
    lecturer_email: str = ""
    campus: str = ""
    qualification: str = ""   # qualification code, e.g. ICT60220


@dataclass
class MergedCourse:
    """The merged structure across all LAPS in an upload."""
    laps: list[str] = field(default_factory=list)
    sessions: list[dict] = field(default_factory=list)
    units: list[str] = field(default_factory=list)
    assessments: list[dict] = field(default_factory=list)
    shifted_units: list[dict] = field(default_factory=list)   # [{code, from, to, note}]
    combined_sessions: list[dict] = field(default_factory=list)  # [{title, units}]
    delivery: str = ""
    lecturers: list[dict] = field(default_factory=list)
    campuses: list[str] = field(default_factory=list)
    is_multi_lap: bool = False
    notes: list[str] = field(default_factory=list)


def _name_re() -> re.Pattern:
    return re.compile(r"learning[\s_]+and[\s_]+assessment[\s_]+plan|\blap\b|f122a14", re.I)


def detect_all_laps(docs: list[SourceDoc]) -> list[SourceDoc]:
    """Detect every LAP in the document set (deduped by filename).

    Returns them in document order. A single-LAP upload returns a one-element
    list, so callers can treat the single-LAP and multi-LAP cases uniformly.
    """
    name_re = _name_re()
    content_re = re.compile(r"learning\s+and\s+assessment\s+plan", re.I)
    found: list[SourceDoc] = []
    seen_names: set[str] = set()
    # 1) filename match (most reliable)
    for d in docs:
        if name_re.search(d.filename or "") and d.filename not in seen_names:
            found.append(d)
            seen_names.add(d.filename)
    # 2) content fallback for any doc not already matched
    if not found:
        for d in docs:
            for s in d.sections:
                if content_re.search((s.heading or "") + " " + (s.text or "")[:2000]):
                    if d.filename not in seen_names:
                        found.append(d)
                        seen_names.add(d.filename)
                    break
    # De-duplicate near-identical LAP files (same content, different name) by
    # session count + first topic, so two copies of the same plan don't double
    # the schedule.
    dedup: list[SourceDoc] = []
    seen_sig: set[str] = set()
    for d in found:
        _sig = _lap_signature(d)
        if _sig and _sig in seen_sig:
            continue
        if _sig:
            seen_sig.add(_sig)
        dedup.append(d)
    return dedup


def _lap_signature(doc: SourceDoc) -> str:
    """A rough fingerprint so two copies of the same plan collapse to one."""
    topics = [s.heading for s in doc.sections[:40] if s.heading and s.heading.strip()]
    text_head = " ".join((s.text or "") for s in doc.sections[:5])[:400]
    return f"{len(topics)}|{topics[0] if topics else ''}|{text_head[:80]}"


def _doc_text(doc: SourceDoc) -> str:
    """All the text + table cells of a doc, flattened (for regex extraction)."""
    parts: list[str] = []
    for s in doc.sections:
        parts.append(s.text or "")
        for t in (s.tables or []):
            for row in t:
                parts.extend((c or "") for c in row)
    return "\n".join(parts)


def _extract_unit_codes(doc: SourceDoc) -> list[str]:
    """Pull TAFE unit codes (3-7 letters + 3-5 digits) from a doc's sections
    AND tables (the 'Unit Information' table is where they live)."""
    unit_re = re.compile(r"\b([A-Z]{3,7}\d{3,5})\b")
    seen: set[str] = set()
    out: list[str] = []
    for m in unit_re.findall(_doc_text(doc)):
        # Filter obvious non-units: qualification codes are handled separately,
        # and 'SC-300' / 'AZ-801' style lab codes have a hyphen (won't match).
        if m not in seen:
            seen.add(m)
            out.append(m)
    return out


def _extract_qualification(doc: SourceDoc) -> str:
    """The qualification code — look for the 'Qualification national code and
    title' table row first (most reliable), then a heuristic scan."""
    text = _doc_text(doc)
    # 1) explicit 'Qualification ... ICTxxxx' row
    m = re.search(r"[Qq]ualification\D{0,40}?\b([A-Z]{2,5}\d{4,5})\b", text)
    if m:
        return m.group(1)
    # 2) 'diploma' / 'certificate' nearby
    qual_re = re.compile(
        r"(?:diploma|certificate|advanced\s+diploma)\D{0,40}?\b([A-Z]{2,5}\d{4,5})\b",
        re.I,
    )
    for m in qual_re.finditer(text):
        return m.group(1)
    # 3) most common 6-char code in the first chunk
    codes = re.findall(r"\b([A-Z]{2,5}\d{4,5})\b", text[:1500])
    if codes:
        return max(set(codes), key=codes.count)
    return ""


def parse_lap(doc: SourceDoc, lap_file: str | None = None) -> LapStructure:
    """Parse one LAP's authoritative structure using the deterministic parser
    (LAPDoc) + unit/qualification extraction from the doc text.

    Hybrid strategy:
      1. Try the deterministic LAPDoc parser (fast, free, handles F122A14).
      2. If it returns 0 sessions, fall back to LLM extraction (flexible,
         handles any template variation).
      3. Unit codes + qualification always come from the doc text/tables.
    """
    from .cli import _lap_authoritative_data

    st = LapStructure(filename=doc.filename)
    d = None
    if lap_file:
        try:
            d = _lap_authoritative_data(lap_file)
        except Exception:
            d = None
    if d:
        st.sessions = d.get("sessions") or []
        st.assessments = d.get("assessments") or []
        st.delivery = d.get("delivery") or ""
        st.lecturer_name = d.get("lecturer_name") or ""
        st.lecturer_email = d.get("lecturer_email") or ""
        st.campus = d.get("campus") or ""

    # Hybrid fallback: if the deterministic parser found 0 sessions but the
    # LAP clearly has a session schedule (multiple tables), try LLM extraction.
    if not st.sessions:
        llm_data = _llm_extract_lap(doc)
        if llm_data:
            st.sessions = llm_data.get("sessions") or []
            if not st.assessments:
                st.assessments = llm_data.get("assessments") or []
            if not st.delivery:
                st.delivery = llm_data.get("delivery") or ""
            if not st.lecturer_name:
                st.lecturer_name = llm_data.get("lecturer_name") or ""
                st.lecturer_email = llm_data.get("lecturer_email") or ""
                st.campus = llm_data.get("campus") or ""

    # Unit codes + qualification come from the doc text/tables (the LAPDoc
    # parser doesn't pull them).
    st.qualification = _extract_qualification(doc)
    # Units = all codes except the qualification (which is the course, not a unit).
    st.units = [u for u in _extract_unit_codes(doc) if u != st.qualification]
    return st


def _llm_extract_lap(doc: SourceDoc) -> dict | None:
    """LLM fallback: send the LAP's tables to the LLM and ask it to extract
    the course structure (sessions, assessments, lecturer, delivery).

    Returns a dict matching the same shape as _lap_authoritative_data(),
    or None if the LLM is unavailable or returns unparseable output.
    """
    import json
    from .convert import _chat

    # Build a compact representation of all tables in the LAP
    tables_md = []
    for i, s in enumerate(doc.sections):
        for j, t in enumerate(s.tables or []):
            if len(t) < 2:  # skip single-row tables
                continue
            header = " | ".join((c or "")[:40] for c in t[0])
            rows = []
            for row in t[1:]:
                rows.append(" | ".join((c or "")[:60] for c in row))
            tables_md.append(
                f"### Table {i}.{j} ({len(t)} rows)\n"
                f"Headers: {header}\n"
                + "\n".join(rows[:25])  # cap at 25 rows
            )
    if not tables_md:
        return None

    tables_text = "\n\n".join(tables_md)
    # Cap total size to stay within token limits
    if len(tables_text) > 12000:
        tables_text = tables_text[:12000] + "\n... [truncated]"

    system = (
        "You extract structured course data from a TAFE Learning & Assessment Plan. "
        "Respond with valid JSON only. Do not invent data — only extract what is "
        "present in the tables. If a field is not present, use an empty string or "
        "empty list.\n\n"
        "Return JSON: {\n"
        '  "sessions": [{"title": "...", "hours": 0, "out_of_class": 0}],\n'
        '  "assessments": [{"name": "...", "due": "Week N", "weight": "..."}],\n'
        '  "delivery": "Semester X YYYY",\n'
        '  "lecturer_name": "...",\n'
        '  "lecturer_email": "...",\n'
        '  "campus": "..."\n'
        "}"
    )

    user = (
        f"LAP filename: {doc.filename}\n\n"
        f"TABLES:\n{tables_text}"
    )

    try:
        raw = _chat(system, user, max_tokens=2000, json_mode=True, role="lap_extract")
        # Strip markdown code fences if present
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1] if "\n" in raw else raw[3:]
            if raw.endswith("```"):
                raw = raw[:-3]
            raw = raw.strip()
        data = json.loads(raw)
        # Validate: sessions must be a list of dicts with "title"
        if isinstance(data.get("sessions"), list):
            valid = [s for s in data["sessions"] if isinstance(s, dict) and s.get("title")]
            data["sessions"] = valid
        else:
            data["sessions"] = []
        if isinstance(data.get("assessments"), list):
            valid = [a for a in data["assessments"] if isinstance(a, dict) and a.get("name")]
            data["assessments"] = valid
        else:
            data["assessments"] = []
        print(f"[lap-llm] extracted {len(data['sessions'])} sessions, "
              f"{len(data['assessments'])} assessments, "
              f"lecturer={data.get('lecturer_name') or '—'}", file=sys.stderr)
        return data
    except Exception as e:
        print(f"[lap-llm] extraction failed: {e}", file=sys.stderr)
        return None


def _normalize_topic(t: str) -> str:
    """Normalize a session topic for dedup (case/punct/whitespace-insensitive)."""
    t = re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()
    return t


def merge_laps(structures: list[LapStructure]) -> MergedCourse:
    """Merge the per-LAP structures into a single course skeleton.

    Rules:
      * Sessions: union across LAPS, deduped by normalized topic. Order is
        preserved (LAP order, then session order). A session topic that appears
        in more than one LAP is *combined* — its unit list is the union of the
        units that LAP carried it under.
      * Units: union across LAPS (deduped, order preserved).
      * Shifted units: a unit code whose *qualification* (from the LAP it
        appears in) differs from the host course's primary qualification is
        flagged as shifted (the "moved here from another qualification" case).
      * Assessments: union (deduped by name).
      * Lecturers / campuses / delivery: union.
    """
    mc = MergedCourse()
    if not structures:
        return mc
    mc.laps = [s.filename for s in structures]
    mc.is_multi_lap = len(structures) > 1

    # --- Sessions (union, deduped by topic) ---
    by_topic: dict[str, dict] = {}
    for s in structures:
        carried_units = set(s.units)
        for sess in s.sessions:
            topic = sess.get("title") or sess.get("topic") or ""
            key = _normalize_topic(topic) or f"__{len(by_topic)}"
            if key in by_topic:
                # combined: another LAP also delivered this topic
                existing = by_topic[key]
                existing.setdefault("_units", set()).update(carried_units)
                existing.setdefault("_laps", []).append(s.filename)
            else:
                by_topic[key] = {
                    "title": topic or f"Session {len(by_topic) + 1}",
                    "hours": sess.get("hours") or sess.get("faceToFaceHours") or "",
                    "out_of_class": sess.get("out_of_class") or sess.get("outOfClassStudyHours") or "",
                    "_units": set(carried_units),
                    "_laps": [s.filename],
                }
    mc.sessions = list(by_topic.values())
    # Combined sessions = topics delivered by more than one LAP.
    for sess in mc.sessions:
        if len(sess.get("_laps", [])) > 1:
            mc.combined_sessions.append({
                "title": sess["title"],
                "units": sorted(sess.get("_units", set())),
                "laps": sess["_laps"],
            })

    # --- Units (union) ---
    seen_u: set[str] = set()
    for s in structures:
        for u in s.units:
            if u not in seen_u:
                seen_u.add(u)
                mc.units.append(u)

    # --- Shifted units: unit code whose qualification differs from host ---
    # Determine the host qualification = the most common qualification across
    # the LAPS (the course the student is enrolled in).
    qual_counts: dict[str, int] = {}
    for s in structures:
        if s.qualification:
            qual_counts[s.qualification] = qual_counts.get(s.qualification, 0) + 1
    host_qual = max(qual_counts, key=qual_counts.get) if qual_counts else ""
    seen_shift: set[str] = set()
    for s in structures:
        if not s.qualification or s.qualification == host_qual:
            continue
        for u in s.units:
            if u in seen_shift:
                continue
            seen_shift.add(u)
            mc.shifted_units.append({
                "code": u,
                "from": s.qualification,
                "to": host_qual,
                "note": (
                    f"{u} is delivered from the {s.qualification} qualification "
                    f"but combined into this {host_qual} delivery"
                ),
            })

    # --- Assessments (union by name) ---
    seen_a: set[str] = set()
    for s in structures:
        for a in s.assessments:
            name = a.get("name") or "Assessment"
            if name not in seen_a:
                seen_a.add(name)
                mc.assessments.append(a)

    # --- Lecturers / campuses / delivery ---
    seen_l: set[str] = set()
    for s in structures:
        if s.lecturer_name and s.lecturer_name not in seen_l:
            seen_l.add(s.lecturer_name)
            mc.lecturers.append({
                "name": s.lecturer_name,
                "email": s.lecturer_email,
            })
    for s in structures:
        if s.campus and s.campus not in mc.campuses:
            mc.campuses.append(s.campus)
    deliveries = [s.delivery for s in structures if s.delivery]
    if deliveries:
        mc.delivery = deliveries[0] if len(set(deliveries)) == 1 else " / ".join(sorted(set(deliveries)))

    # --- Notes for the description ---
    if mc.is_multi_lap:
        mc.notes.append(
            f"Delivered from {len(structures)} Learning & Assessment Plans: "
            + ", ".join(s.filename for s in structures)
        )
    if mc.shifted_units:
        names = ", ".join(su["code"] for su in mc.shifted_units)
        mc.notes.append(f"Shifted/combined units across qualifications: {names}")
    if mc.combined_sessions:
        titles = ", ".join(c["title"] for c in mc.combined_sessions)
        mc.notes.append(f"Sessions combined from multiple LAPS: {titles}")
    return mc


def merged_to_skeleton_block(mc: MergedCourse) -> str:
    """Render a MergedCourse as the AUTHORITATIVE skeleton block for the
    planning prompt (single-LAP and multi-LAP use the same shape)."""
    if not mc.sessions:
        return ""
    _lines = [
        "AUTHORITATIVE LAP SKELETON (parsed from the Learning & Assessment Plan(s) — "
        "this is the ground truth. Conform to it exactly; do NOT invent a different "
        f"session count, order, or unit code) — {len(mc.laps)} LAP(s) merged."
    ]
    if mc.units:
        _lines.append(
            "UNIT CODES (use these EXACT codes in session `code` fields and any unit "
            "references — never invent or substitute a different code): " + ", ".join(mc.units)
        )
    _lines.append(
        f"SESSION SCHEDULE ({len(mc.sessions)} sessions — produce exactly this many, "
        "in this order, with these topics):"
    )
    for i, ss in enumerate(mc.sessions, 1):
        _line = f"  {i}. {ss.get('title','?')}"
        if ss.get("hours"):
            _line += f" ({ss['hours']}h face-to-face)"
        if ss.get("out_of_class"):
            _line += f" (+{ss['out_of_class']}h out of class)"
        _lines.append(_line)
    if mc.assessments:
        _lines.append(
            "ASSESSMENT SCHEDULE (assign these to the sessions that carry them — "
            "do not invent additional assessments):"
        )
        for a in mc.assessments:
            _line = f"  - {a.get('name','Assessment')}"
            if a.get("due"):
                _line += f" — {a['due']}"
            if a.get("weight"):
                _line += f" ({a['weight']})"
            _lines.append(_line)
    if mc.delivery:
        _lines.append(f"DELIVERY PERIOD: {mc.delivery}")
    if mc.lecturers:
        _lines.append(
            "LECTURER(S): "
            + "; ".join(f"{l['name']} {l.get('email','')}".strip() for l in mc.lecturers)
        )
    if mc.campuses:
        _lines.append(f"CAMPUS: {', '.join(mc.campuses)}")
    if mc.shifted_units:
        _lines.append(
            "SHIFTED/COMBINED UNITS (call these out explicitly in the course "
            "description — they came from another qualification and are combined "
            "into this delivery): "
            + "; ".join(f"{su['code']} ({su['from']} → {su['to']})" for su in mc.shifted_units)
        )
    _lines.append(
        "Rules for the skeleton: (1) The session count and topics above are FINAL — "
        "do not add, remove, or reorder sessions. (2) Unit codes above are FINAL — "
        "use them verbatim in `code` fields (e.g. if the unit is ICTNWK557 the code "
        "is like ICTNWK557_S01, never PPT_S01 or any other code). (3) If a session's "
        "source material is thin, still emit the session with a `notes` field "
        "describing the gap — do not drop it. (4) The course description MUST "
        "explicitly state the shifted/combined units and why they are delivered "
        "together."
    )
    return "\n".join(_lines) + "\n\n"


def build_merged(
    docs: list[SourceDoc],
    input_path: str | None = None,
    designated_lap: str | None = None,
) -> MergedCourse:
    """Convenience: detect all LAPS in `docs`, parse each, and merge.

    `input_path` (the upload dir) is used to locate each LAP's .docx for the
    deterministic parser.

    `designated_lap` — if the user explicitly selected a LAP file (via the UI),
    use it as the sole LAP and skip auto-detection. This is critical: the
    filename regex in detect_all_laps() can pick the wrong files when the
    upload contains multiple documents with similar names.
    """
    if designated_lap:
        # User explicitly designated a LAP — use it, skip auto-detection.
        lap_doc = next(
            (d for d in docs if d.filename == designated_lap), None
        )
        if lap_doc is None:
            lap_doc = next(
                (d for d in docs if designated_lap.lower().endswith(d.filename.lower())),
                None,
            )
        if lap_doc is None:
            lap_doc = next(
                (d for d in docs if d.filename.lower().endswith(designated_lap.lower())),
                None,
            )
        if lap_doc:
            laps = [lap_doc]
            import sys
            print(f"[lap-merge] using designated LAP: {lap_doc.filename}", file=sys.stderr)
        else:
            laps = detect_all_laps(docs)
    else:
        laps = detect_all_laps(docs)
    structures: list[LapStructure] = []
    for lap_doc in laps:
        lap_file = None
        if input_path:
            _base = Path(input_path)
            # Try direct path first (flat upload dir)
            _p = _base / lap_doc.filename
            if _p.exists():
                lap_file = str(_p)
            else:
                # Search subdirectories (local testing / nested uploads)
                for _f in _base.rglob(lap_doc.filename):
                    if _f.is_file():
                        lap_file = str(_f)
                        break
                if lap_file is None:
                    # Fuzzy: search by basename (handle path-prefixed filenames)
                    _bn = Path(lap_doc.filename).name
                    for _f in _base.rglob(_bn):
                        if _f.is_file():
                            lap_file = str(_f)
                            break
        structures.append(parse_lap(lap_doc, lap_file))
    return merge_laps(structures)
