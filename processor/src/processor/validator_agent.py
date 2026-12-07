"""ValidatorAgent — cross-checks the final package against the merged structure.

The last agent in the crew. It is **deterministic** (no LLM call) — it parses
the generated package (Canvas MD files) and compares it against the
MergedCourse (the authoritative ground truth from the LAP merge) and reports
gaps.

Checks performed:
  1. **Session count** — the number of session files should match the LAP.
  2. **Unit codes** — session files should use the LAP's unit codes
     (e.g. `ICTNWK557_S01`, not `PPT_S01`).
  3. **Boilerplate placement** — RPL/Plagiarism/Resit/Absences should be in
     the Welcome module, not in Session 1.
  4. **Assessment completeness** — all assessments from the LAP should be
     present in the package.
  5. **Description page** — the "About this course" page should be present in
     the Welcome module.
  6. **Shifted/combined units** — if the LAP has shifted/combined units, they
     should be stated in the description.

Output: a `ValidationReport` dataclass with `passed` (bool), `checks`
(list of `CheckResult`), and `gaps` (list of gap descriptions). Can also be
rendered as a Markdown report or JSON.

Design:
  * Deterministic — no LLM, no network, fully testable.
  * Runs *after* the package is built (end of the pipeline).
  * The report is saved as `validation_report.json` + printed to stderr.
  * A failure here does NOT block the package (the package is still
    delivered) — it flags gaps for the operator to review.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .lap_merge import MergedCourse


@dataclass
class CheckResult:
    name: str
    passed: bool
    details: str = ""
    severity: str = "warning"  # "error" | "warning" | "info"


@dataclass
class ValidationReport:
    passed: bool = False
    checks: list[CheckResult] = field(default_factory=list)
    course_title: str = ""
    session_count_expected: int = 0
    session_count_found: int = 0

    @property
    def gaps(self) -> list[str]:
        return [c.details for c in self.checks if not c.passed]

    def to_markdown(self) -> str:
        lines = [
            "# Package Validation Report",
            "",
            f"**Course:** {self.course_title}",
            f"**Result:** {'PASS' if self.passed else 'FAIL'} "
            f"({sum(1 for c in self.checks if c.passed)}/{len(self.checks)} checks passed)",
            "",
            "| Check | Status | Details |",
            "|---|---|---|",
        ]
        for c in self.checks:
            status = "✅" if c.passed else "❌"
            lines.append(f"| {c.name} | {status} | {c.details} |")
        if self.gaps:
            lines.append("")
            lines.append("## Gaps")
            for g in self.gaps:
                lines.append(f"- {g}")
        return "\n".join(lines) + "\n"

    def to_json(self) -> str:
        return json.dumps({
            "passed": self.passed,
            "course_title": self.course_title,
            "session_count_expected": self.session_count_expected,
            "session_count_found": self.session_count_found,
            "checks": [asdict(c) for c in self.checks],
            "gaps": self.gaps,
        }, indent=2, ensure_ascii=False)


def _read_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def _session_files(pkg: Path) -> list[Path]:
    """Find session-*.md files (the per-session pages).

    Checks the package root, Pages/, and output/ (common package layouts).
    """
    for subdir in [pkg, pkg / "Pages", pkg / "output"]:
        files = sorted(subdir.glob("session-*.md"))
        if files:
            return files
    return []


def _welcome_text(pkg: Path) -> str:
    """Read the Welcome module (welcome.md or Pages/welcome.md or output/welcome.md)."""
    for candidate in [
        pkg / "welcome.md",
        pkg / "Pages" / "welcome.md",
        pkg / "output" / "welcome.md",
    ]:
        if candidate.exists():
            return _read_file(candidate)
    return ""


def _extract_unit_codes(text: str) -> set[str]:
    """Extract all TAFE unit codes (e.g. ICTNWK557) from the text."""
    return set(re.findall(r"\b[A-Z]{3,7}\d{3,5}\b", text))


def _extract_session_codes(text: str) -> set[str]:
    """Extract session codes (e.g. ICTNWK557_S01) from the text."""
    return set(re.findall(r"\b[A-Z]{3,7}\d{3,5}_S\d{1,3}\b", text))


def validate_package(
    package_dir: Path,
    mc: MergedCourse,
    course_title: str = "",
) -> ValidationReport:
    """Validate the package against the merged structure.

    Returns a ValidationReport with all checks + gaps.
    """
    report = ValidationReport(course_title=course_title)
    checks: list[CheckResult] = []

    # --- 1. Session count ---
    session_files = _session_files(package_dir)
    expected = len(mc.sessions)
    found = len(session_files)
    report.session_count_expected = expected
    report.session_count_found = found
    checks.append(CheckResult(
        name="session_count",
        passed=found == expected,
        details=f"expected {expected} sessions, found {found} files",
        severity="error" if found < expected else "warning",
    ))

    # --- 2. Unit codes ---
    # Check that the package uses the LAP's unit codes (not invented codes).
    lap_units = set(mc.units)
    welcome = _welcome_text(package_dir)
    all_text = welcome + "\n"
    for f in session_files:
        all_text += _read_file(f) + "\n"
    package_units = _extract_unit_codes(all_text)
    missing_units = lap_units - package_units
    # Also check for "invented" codes (codes in the package that are NOT in
    # the LAP and look like session codes, e.g. PPT_S01).
    session_codes = _extract_session_codes(all_text)
    invented = [
        c for c in session_codes
        if not any(c.startswith(u) for u in lap_units)
    ]
    checks.append(CheckResult(
        name="unit_codes",
        passed=not missing_units and not invented,
        details=(
            f"LAP units {sorted(lap_units)} all present"
            if not missing_units and not invented
            else (
                f"missing units: {sorted(missing_units)}; "
                f"invented session codes: {sorted(invented[:5])}"
            )
        ),
        severity="error" if missing_units or invented else "info",
    ))

    # --- 3. Boilerplate placement ---
    # RPL/Plagiarism/Resit/Absences should be in the Welcome module, not
    # Session 1.
    boilerplate_terms = ["RPL", "Plagiarism", "Resit", "Absence", "Absent"]
    in_welcome = [t for t in boilerplate_terms if t.lower() in welcome.lower()]
    session1 = _read_file(session_files[0]) if session_files else ""
    in_session1 = [t for t in boilerplate_terms if t.lower() in session1.lower()]
    checks.append(CheckResult(
        name="boilerplate_placement",
        passed=len(in_session1) == 0,
        details=(
            f"boilerplate in Welcome: {in_welcome or '(none found)'}; "
            f"in Session 1: {in_session1 or '(none — correct)'}"
        ),
        severity="error" if in_session1 else "info",
    ))

    # --- 4. Assessment completeness ---
    welcome_and_all = welcome + "\n" + all_text
    missing_assessments = []
    for a in mc.assessments:
        name = a.get("name", "")
        if name and name.lower() not in welcome_and_all.lower():
            missing_assessments.append(name)
    checks.append(CheckResult(
        name="assessment_completeness",
        passed=not missing_assessments,
        details=(
            f"all {len(mc.assessments)} assessments present"
            if not missing_assessments
            else f"missing assessments: {missing_assessments}"
        ),
        severity="error" if missing_assessments else "info",
    ))

    # --- 5. Description page ---
    has_description = "About this course" in welcome or "course description" in welcome.lower()
    checks.append(CheckResult(
        name="description_page",
        passed=has_description,
        details=(
            "'About this course' page present in Welcome"
            if has_description
            else "'About this course' page NOT found in Welcome"
        ),
        severity="warning",
    ))

    # --- 6. Shifted/combined units ---
    if mc.shifted_units:
        shift_codes = [su["code"] for su in mc.shifted_units]
        stated = [c for c in shift_codes if c in welcome]
        checks.append(CheckResult(
            name="shifted_units_stated",
            passed=len(stated) == len(shift_codes),
            details=(
                f"shifted units stated in description: {stated}"
                if stated == shift_codes
                else f"shifted units NOT stated: {set(shift_codes) - set(stated)}"
            ),
            severity="warning",
        ))
    elif mc.combined_sessions:
        checks.append(CheckResult(
            name="shifted_units_stated",
            passed=True,
            details=f"combined sessions present: {len(mc.combined_sessions)} (no shift to state)",
            severity="info",
        ))

    report.checks = checks
    report.passed = all(c.passed for c in checks if c.severity == "error")
    return report


def run_validation(
    package_dir: Path,
    mc: MergedCourse,
    course_title: str = "",
) -> ValidationReport:
    """Validate + save the report + print a summary to stderr."""
    report = validate_package(package_dir, mc, course_title)
    # Save the report to the package directory.
    try:
        (package_dir / "validation_report.json").write_text(
            report.to_json(), encoding="utf-8"
        )
        (package_dir / "validation_report.md").write_text(
            report.to_markdown(), encoding="utf-8"
        )
    except Exception:
        pass
    # Print a summary.
    status = "PASS" if report.passed else "FAIL"
    n_pass = sum(1 for c in report.checks if c.passed)
    n_total = len(report.checks)
    print(
        f"[validator] {status}: {n_pass}/{n_total} checks passed "
        f"({len(report.gaps)} gaps)",
        file=sys.stderr,
    )
    for g in report.gaps:
        print(f"[validator]   gap: {g}", file=sys.stderr)
    return report
