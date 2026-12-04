"""Core data model shared across the pipeline. Pure stdlib — no deps."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Literal

DocKind = Literal["pdf", "docx", "pptx"]
PageType = Literal["OVERVIEW", "MODULE", "LAB", "LAB_SETUP", "QUIZ", "ASSIGNMENT"]


@dataclass
class Section:
    """One reading-order slice of a source document."""

    id: str                      # stable ref, e.g. "docx-01#s-004"
    doc_id: str
    level: int = 1               # heading level (0 = body before any heading)
    heading: str = ""
    text: str = ""
    tables: list[list[list[str]]] = field(default_factory=list)
    image_refs: list[str] = field(default_factory=list)


@dataclass
class ImageRef:
    """An image pulled from a source document, ready for media/."""

    doc_id: str
    original_name: str
    suggested_name: str          # final name inside media/
    blob: bytes                  # in-memory only; written at packaging time
    content_type: str = "image/png"


@dataclass
class SourceDoc:
    doc_id: str
    filename: str
    kind: DocKind
    title: str = ""
    sections: list[Section] = field(default_factory=list)
    images: list[ImageRef] = field(default_factory=list)
    extraction: str = ""         # "di" | "python-docx" | "python-pptx"
    pages: int = 0


@dataclass
class PageSpec:
    file: str                    # session-1.md
    title: str
    slug: str
    type: PageType
    order: int
    points: int | None = None
    required_percent: int | None = None
    source_refs: list[str] = field(default_factory=list)
    notes: str = ""


@dataclass
class SessionSpec:
    file: str
    title: str
    code: str
    position: int
    prerequisite: str = ""
    assignment_group: str = ""
    duration: str = ""
    out_of_class: str = ""
    pages: list[PageSpec] = field(default_factory=list)
    notes: str = ""


@dataclass
class CoursePlan:
    course_title: str
    course_code: str
    cluster: str
    start_position: int
    sessions: list[SessionSpec] = field(default_factory=list)
    welcome_titles: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ValidationIssue:
    file: str
    page: str
    rule: str
    message: str
    severity: Literal["error", "warning"] = "error"


@dataclass
class PipelineReport:
    course: str
    model: str
    prompt_version: str
    started: str
    finished: str = ""
    docs: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    media: list[str] = field(default_factory=list)
    issues: list[ValidationIssue] = field(default_factory=list)
    retries: int = 0
    llm_log: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
