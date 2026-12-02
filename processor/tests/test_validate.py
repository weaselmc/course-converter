"""Validator tests — run against real auto-canvas files + synthetic defects.

These prove the Processor's Stage-5 gate matches canvas_import.py's actual
parser: real files that imported fine must pass; synthetic defects must fail
on the right rule.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "processor" / "src"))

from processor.validate import validate_file, validate_package  # noqa: E402
from processor.cli import _format_validation_failure  # noqa: E402
from processor.models import ValidationIssue  # noqa: E402

# auto-canvas now lives as a sibling under C:\Source\repos
AUTOCANVAS = Path(r"C:\Source\repos\auto-canvas")


def test_real_session1_passes():
    if not AUTOCANVAS.exists():
        print("skip: auto-canvas repo not present")
        return
    text = (AUTOCANVAS / "Pages/Session1.md").read_text(encoding="utf-8")
    issues = validate_file(text, "Session1.md")
    errors = [i for i in issues if i.severity == "error"]
    for i in issues:
        print(f"  [{i.severity}] {i.rule}: {i.message}")
    assert not errors, f"unexpected errors: {[ (i.rule, i.message) for i in errors ]}"


def test_real_welcome_home_passes():
    if not (AUTOCANVAS / "Welcome/Home.md").exists():
        print("skip: Welcome pages not present")
        return
    # Welcome pages are standalone (no module block) — the import discovers
    # them but they're not session modules; check page-level rules only.
    text = (AUTOCANVAS / "Welcome/Home.md").read_text(encoding="utf-8")
    assert "# " not in [l for l in text.splitlines() if l.startswith("# ")], "H1 present"
    assert "## Welcome | Wandjoo" in text, "top line must be H2"


def test_h1_rejected():
    md = (
        "<!-- CANVAS_MODULE_START -->\n"
        "MODULE_TITLE: T\nMODULE_CODE: X\nMODULE_POSITION: 1\n"
        "<!-- CANVAS_MODULE_END -->\n\n"
        "<!-- CANVAS_PAGE_START -->\n"
        "PAGE_TITLE: P\nPAGE_SLUG: p\nPAGE_TYPE: MODULE\nPAGE_ORDER: 1\n"
        "<!-- CANVAS_PAGE_END -->\n\n"
        "# Bad H1 title\n\nbody\n"
    )
    issues = validate_file(md, "x.md")
    assert any(i.rule == "heading-level" for i in issues)


def test_quiz_points_mismatch():
    md = (
        "<!-- CANVAS_MODULE_START -->\nMODULE_TITLE: T\nMODULE_CODE: X\nMODULE_POSITION: 1\n"
        "<!-- CANVAS_MODULE_END -->\n\n"
        "<!-- CANVAS_PAGE_START -->\n"
        "PAGE_TITLE: Q\nPAGE_SLUG: q\nPAGE_TYPE: QUIZ\nPAGE_ORDER: 1\n"
        "POINTS: 5\nREQUIRED_PERCENT: 100\n"
        "<!-- CANVAS_PAGE_END -->\n\n"
        "## Q\n\n## Question 1\n\nStem?\n\nA. one\n\nB. two\n\n**Answer: A**\n\n"
        "## Question 2\n\nStem 2?\n\nA. one\n\nB. two\n\n**Answer: B**\n"
    )
    issues = validate_file(md, "x.md")
    assert any(i.rule == "quiz-points" for i in issues), "5 pts for 2 questions must fail"


def test_quiz_answer_not_an_option():
    md = (
        "<!-- CANVAS_MODULE_START -->\nMODULE_TITLE: T\nMODULE_CODE: X\nMODULE_POSITION: 1\n"
        "<!-- CANVAS_MODULE_END -->\n\n"
        "<!-- CANVAS_PAGE_START -->\n"
        "PAGE_TITLE: Q\nPAGE_SLUG: q\nPAGE_TYPE: QUIZ\nPAGE_ORDER: 1\n"
        "POINTS: 1\nREQUIRED_PERCENT: 100\n"
        "<!-- CANVAS_PAGE_END -->\n\n"
        "## Q\n\n## Question 1\n\nStem?\n\nA. one\n\nB. two\n\n**Answer: C**\n"
    )
    issues = validate_file(md, "x.md")
    assert any(i.rule == "quiz-answer" for i in issues)


def test_missing_required_percent():
    md = (
        "<!-- CANVAS_MODULE_START -->\nMODULE_TITLE: T\nMODULE_CODE: X\nMODULE_POSITION: 1\n"
        "<!-- CANVAS_MODULE_END -->\n\n"
        "<!-- CANVAS_PAGE_START -->\n"
        "PAGE_TITLE: Q\nPAGE_SLUG: q\nPAGE_TYPE: QUIZ\nPAGE_ORDER: 1\n"
        "POINTS: 1\n"
        "<!-- CANVAS_PAGE_END -->\n\n"
        "## Q\n\n## Question 1\n\nStem?\n\nA. one\n\nB. two\n\n**Answer: A**\n"
    )
    issues = validate_file(md, "x.md")
    assert any(i.rule == "quiz-percent" for i in issues)


def test_bad_slug_rejected():
    md = (
        "<!-- CANVAS_MODULE_START -->\nMODULE_TITLE: T\nMODULE_CODE: X\nMODULE_POSITION: 1\n"
        "<!-- CANVAS_MODULE_END -->\n\n"
        "<!-- CANVAS_PAGE_START -->\n"
        "PAGE_TITLE: P\nPAGE_SLUG: Bad_Slug!\nPAGE_TYPE: MODULE\nPAGE_ORDER: 1\n"
        "<!-- CANVAS_PAGE_END -->\n\n"
        "## P\n\nbody\n"
    )
    issues = validate_file(md, "x.md")
    assert any(i.rule == "page-slug" for i in issues)


def test_page_order_sequence():
    md = (
        "<!-- CANVAS_MODULE_START -->\nMODULE_TITLE: T\nMODULE_CODE: X\nMODULE_POSITION: 1\n"
        "<!-- CANVAS_MODULE_END -->\n\n"
        "<!-- CANVAS_PAGE_START -->\nPAGE_TITLE: A\nPAGE_SLUG: a\nPAGE_TYPE: MODULE\nPAGE_ORDER: 1\n"
        "<!-- CANVAS_PAGE_END -->\n\n## A\n\nx\n\n"
        "<!-- CANVAS_PAGE_START -->\nPAGE_TITLE: B\nPAGE_SLUG: b\nPAGE_TYPE: MODULE\nPAGE_ORDER: 5\n"
        "<!-- CANVAS_PAGE_END -->\n\n## B\n\ny\n"
    )
    issues = validate_file(md, "x.md")
    assert any(i.rule == "page-order-seq" for i in issues)


def test_media_missing_rejected(tmp_path: Path):
    media = tmp_path / "media"
    media.mkdir()
    (media / "real.png").write_bytes(b"\x89PNG fake")
    md = (
        "<!-- CANVAS_MODULE_START -->\nMODULE_TITLE: T\nMODULE_CODE: X\nMODULE_POSITION: 1\n"
        "<!-- CANVAS_MODULE_END -->\n\n"
        "<!-- CANVAS_PAGE_START -->\nPAGE_TITLE: P\nPAGE_SLUG: p\nPAGE_TYPE: MODULE\nPAGE_ORDER: 1\n"
        "<!-- CANVAS_PAGE_END -->\n\n"
        "## P\n\n![ok](media/real.png)\n\n![ghost](media/missing.png)\n"
    )
    issues = validate_file(md, "x.md", media)
    media_issues = [i for i in issues if i.rule == "media"]
    assert len(media_issues) == 1 and "missing.png" in media_issues[0].message


def test_validation_failure_includes_each_issue():
    errors = [
        ValidationIssue("session-1.md", "Quiz", "quiz-points", "POINTS (5) != question count (2)"),
        ValidationIssue("welcome.md", "Home", "media", "references missing.png"),
    ]

    message = _format_validation_failure(errors)

    assert "validation failed with 2 error(s)" in message
    assert "session-1.md/Quiz [quiz-points]: POINTS (5) != question count (2)" in message
    assert "welcome.md/Home [media]: references missing.png" in message


def test_real_welcome_package_discovers_files():
    if not (AUTOCANVAS / "Welcome/Home.md").exists():
        print("skip: Welcome pages not present")
        return
    # Welcome dir: discovery prefix 'welcome' matches none (files start with
    # Home/.../Lecturer) — that's expected: the Welcome module was imported
    # as standalone pages, not session modules. Just ensure the validator
    # reports the no-files condition cleanly rather than crashing.
    issues = validate_package(AUTOCANVAS / "Welcome")
    assert any(i.rule == "no-files" for i in issues)


if __name__ == "__main__":
    import inspect
    import tempfile

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and inspect.isfunction(v)]
    passed = failed = 0
    for fn in fns:
        try:
            if "tmp_path" in fn.__code__.co_varnames[: fn.__code__.co_argcount]:
                with tempfile.TemporaryDirectory() as td:
                    fn(Path(td))
            else:
                fn()
            print(f"PASS {fn.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"FAIL {fn.__name__}: {e}")
            failed += 1
    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
