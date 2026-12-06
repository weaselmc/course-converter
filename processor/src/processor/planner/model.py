"""The Course Training Plan data model — "the data fields" a course is expressed in.

Pure stdlib (dataclasses) so it's importable anywhere (CLI, web app, tests).
This is the single source of truth that both the LAP renderer and the mapping
matrix renderer read from — change the model, and every rendered artefact updates.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class Qualification:
    code: str = ""                  # "ICT50220"
    title: str = ""                 # "Diploma of Information Technology"
    delivery_period: str = ""       # "2026 Semester 2"
    cluster: str = ""               # "Industry Project"
    location: str = ""              # "Joondalup / A116 / Blackboard, Github, MSLearn"
    mode: str = "Face to Face"      # F2F / Flexible-Online / Work Placement / Blended / Third Party


@dataclass
class Element:
    number: str = ""                # "1"
    title: str = ""                 # "Configure and manage core virtual networks"
    pcs: list[str] = field(default_factory=list)       # ["1.1", "1.2", ...]
    pc_texts: dict[str, str] = field(default_factory=dict)  # {"1.1": "Plan and design ..."}


@dataclass
class Unit:
    code: str = ""                  # "ICTNWK529"
    name: str = ""                  # "Install and manage complex ICT networks"
    training_url: str = ""          # training.gov.au link
    nominal_hours: str = ""         # WA-specific nominal hours (from DTWD)
    elements: list[Element] = field(default_factory=list)
    # many-to-many: the Microsoft certs / learning-path topics this unit draws from
    topics: list[str] = field(default_factory=list)  # e.g. ["AZ-802", "SC-401", "MS-721"]
    topic_note: str = ""            # e.g. "parts of AZ-802" / "across all of them"


@dataclass
class LearningResource:
    id: str = ""                    # "LR1"
    title: str = ""                 # "AZ-802 Microsoft Azure Network Infrastructure"
    kind: str = ""                  # "Learning Path" | "Lab" | "Quiz" | "PPT" | "Guide"
    origin: str = "learning_path"   # "learning_path" | "deck" | "material"
    url: str = ""                   # learning-path URL (e.g. learn.microsoft.com/.../az-802t00)
    ref: str = ""                   # deck: chapter/slide (e.g. "ch 3, slides 12-20")


@dataclass
class AssessmentTask:
    id: str = ""                    # "AT1"
    title: str = ""                 # "Portfolio"
    description: str = ""
    due: str = ""                   # "Week 17"
    hours: str = ""                 # "4"
    covers: list[str] = field(default_factory=list)  # unit codes / topics it evidences


@dataclass
class Session:
    number: int = 0
    part: int = 1                   # which "part" (1 or 2) for the 2-part structure
    hours: int = 0
    units: list[str] = field(default_factory=list)      # unit codes covered
    elements: list[str] = field(default_factory=list)    # "ICTNWK529.2" style refs
    topic: str = ""                 # the session title / topic
    activities: str = ""            # what happens in the session
    resources: list[str] = field(default_factory=list)   # learning-resource titles used
    out_of_class: str = ""
    out_of_class_hours: int = 0


@dataclass
class CriterionMap:
    """One row of the mapping grid: a unit element/PC -> learning resources + ATs."""
    unit: str = ""                  # unit code
    element: str = ""               # "1"
    pc: str = ""                    # "1.1" (or "" for element-level row)
    pc_text: str = ""               # the performance-criterion wording
    lr_refs: dict[str, str] = field(default_factory=dict)  # {"LR1": "ch 3", "LR2": "slide 12"}
    at_refs: list[str] = field(default_factory=list)        # ["AT1", "AT2"]


@dataclass
class Mapping:
    learning_resources: list[LearningResource] = field(default_factory=list)
    assessment_tasks: list[AssessmentTask] = field(default_factory=list)
    criteria: list[CriterionMap] = field(default_factory=list)
    assessment_conditions: list[tuple[str, str]] = field(default_factory=list)  # (condition, comments)


@dataclass
class Lecturer:
    name: str = ""
    phone: str = ""
    email: str = ""
    contact_times: str = ""
    campus: str = ""
    photo: str = ""                 # staff photo filename (e.g. "WorkProfile.png")


@dataclass
class Resources:
    student_supply: str = ""
    college_supply: str = ""


@dataclass
class TrainingPlan:
    """A full course training plan — the data model every renderer reads from."""

    qualification: Qualification = field(default_factory=Qualification)
    units: list[Unit] = field(default_factory=list)
    lecturer: Lecturer = field(default_factory=Lecturer)
    lecturers: list[Lecturer] = field(default_factory=list)  # multi-lecturer (canonical)
    resources: Resources = field(default_factory=Resources)
    assessments: list[AssessmentTask] = field(default_factory=list)
    sessions: list[Session] = field(default_factory=list)
    mapping: Mapping = field(default_factory=Mapping)
    template_version: str = ""      # e.g. "8.0"
    last_updated: str = ""          # "5/12/2026"
    notes: list[str] = field(default_factory=list)

    # ---- convenience -------------------------------------------------------
    def all_lecturers(self) -> list[Lecturer]:
        """All lecturers (multi-lecturer aware). Falls back to the legacy
        single ``lecturer`` field if only that was set."""
        if self.lecturers:
            return list(self.lecturers)
        return [self.lecturer] if self.lecturer.name else []

    def unit_codes(self) -> list[str]:
        return [u.code for u in self.units if u.code]

    def total_session_hours(self) -> int:
        return sum(s.hours for s in self.sessions)

    def total_out_of_class_hours(self) -> int:
        return sum(s.out_of_class_hours for s in self.sessions)

    def find_unit(self, code: str) -> Unit | None:
        for u in self.units:
            if u.code == code:
                return u
        return None

    # ---- serialisation -----------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "TrainingPlan":
        def _fill(cls_, d_):
            import dataclasses
            kw = {}
            for f in dataclasses.fields(cls_):
                if f.name in d_:
                    v = d_[f.name]
                    if dataclasses.is_dataclass(f.type) or (
                        isinstance(f.type, str) and f.type.startswith(("list[", "dict["))
                    ):
                        pass
                    kw[f.name] = v
            return cls_(**kw)
        # Build leaf types first, then composites, then TrainingPlan.
        d = dict(d)
        if "qualification" in d and isinstance(d["qualification"], dict):
            d["qualification"] = Qualification(**d["qualification"])
        if "lecturer" in d and isinstance(d["lecturer"], dict):
            d["lecturer"] = Lecturer(**d["lecturer"])
        if "resources" in d and isinstance(d["resources"], dict):
            d["resources"] = Resources(**d["resources"])
        if "units" in d:
            units = []
            for u in d["units"]:
                u = dict(u)
                u["elements"] = [Element(**e) if isinstance(e, dict) else e for e in u.get("elements", [])]
                units.append(Unit(**u))
            d["units"] = units
        if "assessments" in d:
            d["assessments"] = [AssessmentTask(**a) if isinstance(a, dict) else a for a in d["assessments"]]
        if "sessions" in d:
            d["sessions"] = [Session(**s) if isinstance(s, dict) else s for s in d["sessions"]]
        if "mapping" in d and isinstance(d["mapping"], dict):
            m = dict(d["mapping"])
            m["learning_resources"] = [LearningResource(**x) if isinstance(x, dict) else x for x in m.get("learning_resources", [])]
            m["assessment_tasks"] = [AssessmentTask(**x) if isinstance(x, dict) else x for x in m.get("assessment_tasks", [])]
            m["criteria"] = [CriterionMap(**x) if isinstance(x, dict) else x for x in m.get("criteria", [])]
            m["assessment_conditions"] = [tuple(c) if isinstance(c, list) else c for c in m.get("assessment_conditions", [])]
            d["mapping"] = Mapping(**m)
        return cls(**d)
