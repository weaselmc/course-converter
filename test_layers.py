#!/usr/bin/env python3
"""Layer-by-layer pipeline test harness.

Tests each layer of the course-converter pipeline independently,
reporting input/output for each. Uses a local LLM (Ollama) as
the GPT-4o substitute.

Usage:
    OPENAI_COMPATIBLE_BASE_URL=http://localhost:11434/v1 \
    AZURE_OPENAI_DEPLOYMENT=hermes3:70b \
    python3 test_layers.py <path-to-course-folder>
"""
import json
import os
import sys
import time
import pathlib

# Add the processor to the path
sys.path.insert(0, str(pathlib.Path(__file__).parent / "processor" / "src"))

# Force fresh imports
for mod in list(sys.modules.keys()):
    if 'processor' in mod:
        del sys.modules[mod]

# Configure for local LLM
os.environ.setdefault("OPENAI_COMPATIBLE_BASE_URL", "http://localhost:11434/v1")
os.environ.setdefault("AZURE_OPENAI_DEPLOYMENT", os.environ.get("OLLAMA_MODEL", "hermes3:70b"))
os.environ.setdefault("TEMPERATURE", "0.0")

from processor.extract import ingest
from processor.convert import detect_lap, plan_course, _source_digest
from processor.lap_merge import (
    detect_all_laps, build_merged, parse_lap,
    merged_to_skeleton_block, _extract_unit_codes, _extract_qualification,
)
from processor.models import SourceDoc
import json as _json


def banner(title: str):
    print(f"\n{'=' * 70}")
    print(f"  {title}")
    print(f"{'=' * 70}")


def report(data: dict, max_len: int = 500):
    """Pretty-print a dict, truncating long values."""
    for k, v in data.items():
        if isinstance(v, str) and len(v) > max_len:
            v = v[:max_len] + f"... [{len(v)} chars]"
        elif isinstance(v, list) and len(v) > 10:
            v = v[:5] + [f"... [{len(v)} items]"]
        print(f"  {k}: {v}")


def main():
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <path-to-course-folder>")
        sys.exit(1)

    base = pathlib.Path(sys.argv[1])
    if not base.exists():
        print(f"Error: {base} does not exist")
        sys.exit(1)

    # Collect files (skip PDFs — need Azure DI for those)
    all_files = sorted([
        f for f in base.rglob('*')
        if f.is_file() and f.suffix.lower() in ['.docx', '.xlsx']
    ])
    pdfs = sorted([
        f for f in base.rglob('*')
        if f.is_file() and f.suffix.lower() == '.pdf'
    ])
    print(f"Course folder: {base}")
    print(f"Files found: {len(all_files)} docx/xlsx + {len(pdfs)} pdf (skipped — need Azure DI)")
    for f in all_files:
        print(f"  {f.name} ({f.stat().st_size:,} bytes)")

    # ═══════════════════════════════════════════════════════════════
    # LAYER 1: INGEST
    # ═══════════════════════════════════════════════════════════════
    banner("LAYER 1: INGEST (extract.py)")
    t0 = time.time()
    docs = ingest([str(f) for f in all_files])
    t1 = time.time()
    print(f"  Time: {t1-t0:.1f}s")
    print(f"  Docs ingested: {len(docs)}")
    for d in docs:
        print(f"    '{d.filename}' ({d.kind}, {len(d.sections)} sections, {len(d.images)} images)")
    
    if not docs:
        print("  ERROR: No docs ingested. Stopping.")
        sys.exit(1)

    # ═══════════════════════════════════════════════════════════════
    # LAYER 2: LAP DETECTION
    # ═══════════════════════════════════════════════════════════════
    banner("LAYER 2: LAP DETECTION (convert.py + lap_merge.py)")
    t0 = time.time()
    lap = detect_lap(docs)
    laps = detect_all_laps(docs)
    t1 = time.time()
    print(f"  Time: {t1-t0:.1f}s")
    print(f"  Primary LAP: '{lap.filename if lap else None}'")
    print(f"  All LAPs detected: {[l.filename for l in laps]}")
    
    # Show which files matched the regex
    import re
    name_re = re.compile(r"learning[\s_]+and[\s_]+assessment[\s_]+plan|\blap\b|f122a14", re.I)
    matched = [d.filename for d in docs if name_re.search(d.filename or "")]
    print(f"  Regex matches: {matched}")
    
    if lap is None:
        print("  ERROR: No LAP detected. Stopping.")
        sys.exit(1)

    # ═══════════════════════════════════════════════════════════════
    # LAYER 3: LAP PARSING (deterministic)
    # ═══════════════════════════════════════════════════════════════
    banner("LAYER 3: LAP PARSING — DETERMINISTIC (lap_parse.py)")
    t0 = time.time()
    from processor.cli import _lap_authoritative_data
    lap_path = str(base / "KADs" / "LAP" / lap.filename) if (base / "KADs" / "LAP" / lap.filename).exists() else None
    if lap_path is None:
        # Try to find it in the upload
        for f in all_files:
            if f.name == lap.filename:
                lap_path = str(f)
                break
    if lap_path:
        d = _lap_authoritative_data(lap_path)
        if d:
            print(f"  Sessions: {len(d['sessions'])}")
            for s in d['sessions'][:5]:
                print(f"    {s['title'][:60]} ({s.get('hours', 0)} hrs)")
            if len(d['sessions']) > 5:
                print(f"    ... [{len(d['sessions'])} total]")
            print(f"  Assessments: {len(d['assessments'])}")
            for a in d['assessments']:
                print(f"    {a['name'][:40]} — {a['due']} ({a['weight']})")
            print(f"  Lecturer: {d.get('lecturer_name', 'N/A')}")
            print(f"  Delivery: {d.get('delivery', 'N/A')}")
        else:
            print("  DETERMINISTIC PARSER RETURNED NONE")
    else:
        print("  LAP file not found on disk for deterministic parser")
    t1 = time.time()
    print(f"  Time: {t1-t0:.1f}s")

    # ═══════════════════════════════════════════════════════════════
    # LAYER 3b: LAP PARSING (LLM fallback)
    # ═══════════════════════════════════════════════════════════════
    banner("LAYER 3b: LAP PARSING — LLM FALLBACK (lap_merge.py)")
    t0 = time.time()
    from processor.lap_merge import _llm_extract_lap
    llm_data = _llm_extract_lap(lap)
    if llm_data:
        print(f"  Sessions: {len(llm_data['sessions'])}")
        for s in llm_data['sessions'][:5]:
            print(f"    {s['title'][:60]} ({s.get('hours', 0)} hrs)")
        if len(llm_data['sessions']) > 5:
            print(f"    ... [{len(llm_data['sessions'])} total]")
        print(f"  Assessments: {len(llm_data['assessments'])}")
        print(f"  Lecturer: {llm_data.get('lecturer_name', 'N/A')}")
        print(f"  Delivery: {llm_data.get('delivery', 'N/A')}")
    else:
        print("  LLM FALLBACK RETURNED NONE")
    t1 = time.time()
    print(f"  Time: {t1-t0:.1f}s")

    # ═══════════════════════════════════════════════════════════════
    # LAYER 4: LAP MERGE
    # ═══════════════════════════════════════════════════════════════
    banner("LAYER 4: LAP MERGE (lap_merge.py)")
    t0 = time.time()
    _mc = build_merged(docs, str(base), designated_lap=lap.filename)
    t1 = time.time()
    print(f"  Time: {t1-t0:.1f}s")
    print(f"  Sessions: {len(_mc.sessions)}")
    for s in _mc.sessions[:5]:
        print(f"    {s['title'][:60]}")
    if len(_mc.sessions) > 5:
        print(f"    ... [{len(_mc.sessions)} total]")
    print(f"  Units: {_mc.units}")
    print(f"  Assessments: {len(_mc.assessments)}")
    print(f"  Lecturers: {[l['name'] for l in _mc.lecturers]}")
    print(f"  Delivery: {_mc.delivery}")
    print(f"  Is multi-LAP: {_mc.is_multi_lap}")

    # ═══════════════════════════════════════════════════════════════
    # LAYER 5: SKELETON BLOCK
    # ═══════════════════════════════════════════════════════════════
    banner("LAYER 5: SKELETON BLOCK (lap_merge.py)")
    skeleton = merged_to_skeleton_block(_mc)
    print(f"  Length: {len(skeleton)} chars")
    print(f"  Preview:")
    for line in skeleton.split('\n')[:15]:
        print(f"    {line}")
    if len(skeleton.split('\n')) > 15:
        print(f"    ... [{len(skeleton.split(chr(10)))} total lines]")

    # ═══════════════════════════════════════════════════════════════
    # LAYER 6: COURSE PLANNING (LLM)
    # ═══════════════════════════════════════════════════════════════
    banner("LAYER 6: COURSE PLANNING (LLM)")
    print("  (Calling LLM for course plan — this may take a minute...)")
    t0 = time.time()
    try:
        plan = plan_course(
            docs,
            lap_filename=lap.filename,
            lap_data={
                "sessions": _mc.sessions,
                "units": _mc.units,
                "assessments": _mc.assessments,
                "delivery": _mc.delivery,
                "lecturer_name": _mc.lecturers[0]["name"] if _mc.lecturers else "",
            },
            lap_skeleton=skeleton,
        )
        t1 = time.time()
        print(f"  Time: {t1-t0:.1f}s")
        print(f"  Course: {plan.course_title} ({plan.course_code})")
        print(f"  Cluster: {plan.cluster}")
        print(f"  Sessions: {len(plan.sessions)}")
        for s in plan.sessions[:5]:
            print(f"    {s.file}: {s.title} ({s.code})")
            for p in s.pages:
                print(f"      - {p.title} [{p.type}]")
        if len(plan.sessions) > 5:
            print(f"    ... [{len(plan.sessions)} total]")
    except Exception as e:
        t1 = time.time()
        print(f"  ERROR after {t1-t0:.1f}s: {e}")
        import traceback
        traceback.print_exc()

    # ═══════════════════════════════════════════════════════════════
    # SUMMARY
    # ═══════════════════════════════════════════════════════════════
    banner("TEST SUMMARY")
    print(f"  Files: {len(all_files)}")
    print(f"  Docs: {len(docs)}")
    print(f"  LAP: {lap.filename}")
    print(f"  Sessions (merged): {len(_mc.sessions)}")
    print(f"  Units: {_mc.units}")
    print(f"  Assessments: {len(_mc.assessments)}")
    print(f"  Lecturer: {_mc.lecturers[0]['name'] if _mc.lecturers else 'N/A'}")
    print()


if __name__ == "__main__":
    main()
