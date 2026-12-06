"""Perform Physical Tests (MSL40122) — cluster training plan.

Built from the 2024 LAP (C PPT LAP_s2_2024.docx).
  - 20 sessions x 5h (with a term break after session 10)
  - Units: MSL974016 (Perform physical and mechanical tests), MSL924005 (Process and interpret data)
  - AT1: Assignments Portfolio (TM2, TM3, TM5, TM9, TM11) — ongoing
  - AT2: Written Tests 1 & 2 — Weeks 10 and 16
  - Lecturer: Richard Treasure
  - Blackboard -> Canvas (college LMS change)
"""
from __future__ import annotations

from ..model import (
    TrainingPlan, Qualification, Unit, Element,
    LearningResource, AssessmentTask, Session,
    CriterionMap, Mapping, Lecturer, Resources,
)
from ..extract.dtwd import extract_units

UNIT_ORDER = ["MSL974016", "MSL924005"]

TOPICS = {
    "MSL974016": ["Perform Physical and Mechanical Tests"],
    "MSL924005": ["Process and Interpret Data"],
}

TOPIC_TITLES = {
    "PPT Training Manual": "Perform Physical and Mechanical Tests — Training Manual",
    "PPT Workbook": "Perform Physical and Mechanical Tests — Workbook",
}

LR_ORDER = ["PPT Training Manual", "PPT Workbook"]


def _build_units(dtwd: dict) -> list[Unit]:
    units = []
    for code in UNIT_ORDER:
        d = dtwd.get(code, {})
        topics = TOPICS.get(code, [])
        elements = [
            Element(number=e["number"], title=e["title"],
                    pcs=[pc["number"] for pc in e["pcs"]],
                    pc_texts={pc["number"]: pc["title"] for pc in e["pcs"]})
            for e in d.get("elements", [])
        ]
        units.append(Unit(
            code=code, name=d.get("title", code),
            nominal_hours=d.get("nominal_hours", ""),
            training_url=d.get("detail_url", ""),
            topics=topics, elements=elements,
        ))
    return units


def _generate_grid(units: list[Unit]) -> list[CriterionMap]:
    criteria = []
    for u in units:
        for e in u.elements:
            for pc in e.pcs:
                criteria.append(CriterionMap(
                    unit=u.code, element=e.number, pc=pc,
                    pc_text=e.pc_texts.get(pc, ""),
                    lr_refs={"LR1": "Training Manual", "LR2": "Workbook"},
                    at_refs=["AT1", "AT2"],
                ))
    return criteria


def perform_physical_tests(dtwd: dict | None = None) -> TrainingPlan:
    if dtwd is None:
        dtwd = extract_units(UNIT_ORDER)

    q = Qualification(
        code="MSL40122", title="Certificate IV in Laboratory Techniques",
        delivery_period="Semester 2, 2026", cluster="Perform Physical Tests",
        location="East Perth B102.2 / Northbridge Engineering Laboratory / Canvas + MSLearn",
        mode="Face to Face",
    )
    units = _build_units(dtwd)

    lecturer = Lecturer(
        name="Richard Treasure", phone="62112073",
        email="richard.treasure@nmtafe.wa.edu.au",
        contact_times="See timetable", campus="East Perth / Northbridge",
    )
    resources = Resources(
        student_supply="Casio FX82 (or similar) scientific calculator, clear plastic ruler, "
                       "liquid-resistant covered shoes, laboratory coat, safety glasses.",
        college_supply="PPT Training Manual, PPT Workbook, Canvas, lab equipment.",
    )

    assessments = [
        AssessmentTask(
            id="AT1", title="Assignments Portfolio",
            description="Portfolio of completed training-method assignments "
                        "(TM2 Knoop Hardness, TM3 Linear Relationships, TM5 Particle Size "
                        "Distribution, TM9 Charpy Impact, TM11 Concrete Slump & Compression), "
                        "submitted as it progresses.",
            due="Ongoing (final due Week 17)", hours="20", covers=UNIT_ORDER,
        ),
        AssessmentTask(
            id="AT2", title="Written Tests 1 & 2",
            description="Two written tests (Week 10 and Week 16) covering the "
                        "theory and data-processing elements of the unit.",
            due="Weeks 10 and 16", hours="10", covers=UNIT_ORDER,
        ),
    ]

    # 20 sessions x 5h, term break after session 10. Blackboard -> Canvas.
    sessions = [
        Session(1, 1, 5, ["MSL974016", "MSL924005"], [], "Practical laboratory skills + BSKB evaluation",
                "Orientation, practical lab skills, BSKB evaluation", ["PPT Training Manual", "PPT Workbook"],
                "Training manual exercises 1-3 + reading", 2),
        Session(2, 1, 5, ["MSL974016"], [], "TM1 Wet Film Thickness Test",
                "Complete the TM1 Wet Film Thickness Test", ["PPT Training Manual", "PPT Workbook"],
                "Canvas quizzes 1-3 + training manual exercises 1-3", 3),
        Session(3, 1, 5, ["MSL974016"], [], "TM2 Knoop Hardness (AT1) + TM3 Linear Relationships",
                "TM2 Knoop Hardness Test (assessment) and TM3 linear relationships", ["PPT Training Manual", "PPT Workbook"],
                "Canvas quizzes 4-5 + exercises 4-6", 3),
        Session(4, 1, 5, ["MSL974016", "MSL924005"], [], "TM3 Linear Relationships + TM4 Electrical Measurements",
                "TM3 linear relationships and TM4 electrical measurements", ["PPT Training Manual", "PPT Workbook"],
                "Canvas quizzes 6-7 + exercises 7-10", 3),
        Session(5, 1, 5, ["MSL974016"], [], "TM3 Linear Relationships + TM4 Electrical Measurements (cont.)",
                "Continue TM4 electrical measurements", ["PPT Training Manual", "PPT Workbook"],
                "Canvas quizzes 8-10 + exercises 11-13", 3),
        Session(6, 1, 5, ["MSL974016"], [], "Prepare samples for TM5-6 + upload TM1-4 to portfolio (AT1)",
                "Prepare samples for TM5-6; upload TM1-4 results to the Canvas portfolio", ["PPT Training Manual", "PPT Workbook"],
                "Canvas quizzes 11-12 + exercise 14", 3),
        Session(7, 1, 5, ["MSL974016"], [], "TM5 (AT1) Particle Size Distribution (PSD) Test",
                "Complete the TM5 Particle Size Distribution Test (assessment)", ["PPT Training Manual", "PPT Workbook"],
                "Canvas quizzes 13-16 + exercises 15-17", 3),
        Session(8, 1, 5, ["MSL974016"], [], "Northbridge lab: TM6 Californian Bearing Ratio (CBR)",
                "TM6 CBR test at the Northbridge lab", ["PPT Training Manual", "PPT Workbook"],
                "Canvas quizzes 17-18 + exercises 18-25", 3),
        Session(9, 1, 5, ["MSL974016"], [], "Northbridge lab: TM6 CBR + TM7 Soil Permeability + practise",
                "Continue TM6 CBR, TM7 soil permeability, practise test", ["PPT Training Manual", "PPT Workbook"],
                "Canvas quizzes 19-20 + exercises 26-29", 3),
        Session(10, 1, 5, ["MSL924005"], [], "Written Test 1 (AT2)",
                "First written test (assessment)", ["PPT Training Manual"], "Revision", 0),
        Session(11, 2, 5, ["MSL974016"], [], "Northbridge lab: TM8 Vickers Hardness + TM9 (AT1) Charpy Impact + TM10 Tensile",
                "TM8 Vickers Hardness, TM9 Charpy Impact (assessment), TM10 tensile strength tests", ["PPT Training Manual", "PPT Workbook"],
                "Exercise 30", 3),
        Session(12, 2, 5, ["MSL974016"], [], "Northbridge lab: TM11 (AT1) Concrete Slump & Compression (1)",
                "TM11 concrete slump and compression test (assessment)", ["PPT Training Manual", "PPT Workbook"],
                "Exercises 31-32", 2),
        Session(13, 2, 5, ["MSL974016"], [], "Northbridge lab: TM11 (AT1) Concrete Slump & Compression (2)",
                "Continue TM11 concrete slump and compression test", ["PPT Training Manual", "PPT Workbook"],
                "Exercise 33", 3),
        Session(14, 2, 5, ["MSL974016", "MSL924005"], [], "Accuracy & precision + TM12 Measurement Uncertainty",
                "Accuracy and precision, TM12 measurement uncertainty calculations", ["PPT Training Manual", "PPT Workbook"],
                "Canvas quizzes 21-23 + exercise 34", 3),
        Session(15, 2, 5, ["MSL974016"], [], "Update portfolio (AT1) + Canvas quizzes + practise test",
                "Update the Canvas portfolio, complete remaining quizzes, practise test", ["PPT Training Manual"],
                "Canvas quiz 24", 3),
        Session(16, 2, 5, ["MSL924005"], [], "Written Test 2 (AT2)",
                "Second written test (assessment)", ["PPT Training Manual"], "Revision", 0),
        Session(17, 2, 5, ["MSL974016", "MSL924005"], [], "Portfolio — all test results due (AT1)",
                "Submit the full assignments portfolio with all test results", ["PPT Workbook"], "Finalise portfolio", 2),
        Session(18, 2, 5, ["MSL974016", "MSL924005"], [], "Feedback, corrections & resits",
                "Return feedback, corrections, and resit opportunities", [], "Resits as required", 2),
        Session(19, 2, 5, ["MSL974016", "MSL924005"], [], "Feedback & corrections",
                "Final corrections and clarification", [], "", 1),
        Session(20, 2, 5, ["MSL974016", "MSL924005"], [], "Resubmissions as required",
                "Final resubmissions where required", [], "", 1),
    ]

    criteria = _generate_grid(units)
    mapping = Mapping(
        learning_resources=[
            LearningResource(id=f"LR{i+1}", title=TOPIC_TITLES[t],
                             kind="Training Manual / Workbook", origin="material")
            for i, t in enumerate(LR_ORDER)
        ],
        assessment_tasks=assessments,
        criteria=criteria,
        assessment_conditions=[
            ("Open lab / open manual", "Students may use the training manual and workbook."),
            ("Individual", "AT1 and AT2 are assessed individually."),
            ("Authenticity", "Submissions are checked for authenticity."),
            ("Resit", "Two attempts; re-enrol (R) if the second attempt is not satisfactory."),
        ],
    )

    return TrainingPlan(
        qualification=q, units=units, lecturer=lecturer, resources=resources,
        assessments=assessments, sessions=sessions, mapping=mapping,
        template_version="8.0", last_updated="6/12/2026",
        notes=[
            "Test of the deterministic pipeline against the PPT 2024 LAP.",
            "Blackboard -> Canvas (college LMS change).",
        ],
    )
