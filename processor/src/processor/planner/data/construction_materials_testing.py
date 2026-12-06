"""Construction Materials Testing (MSL30122) — cluster training plan.

Built from the current LAP (C CMT LAP.docx, Semester 2 2024).
  - 20 sessions x 5h (term break after session 10)
  - Units: MSL973022 (Conduct laboratory-based acceptance tests for construction
           materials), MSL922002 (Record and present data),
           MSL933009 (Contribute to the achievement of quality objectives)
  - AT1: Written Test (Week 11 + Week 18)
  - AT2: Portfolio (TM6, TM7, TM8) — Weeks 7, 8, 9
  - AT3: Log Book (Excel) — Week 16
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

UNIT_ORDER = ["MSL973022", "MSL922002", "MSL933009"]

TOPICS = {
    "MSL973022": ["Construction Materials Testing"],
    "MSL922002": ["Record and Present Data"],
    "MSL933009": ["Quality Objectives"],
}

LR_ORDER = ["CMT Training Manual", "CMT Workbook"]
TOPIC_TITLES = {
    "CMT Training Manual": "Construction Materials Testing — Training Manual",
    "CMT Workbook": "Construction Materials Testing — Workbook",
}


def _build_units(dtwd: dict) -> list[Unit]:
    units = []
    for code in UNIT_ORDER:
        d = dtwd.get(code, {})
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
            topics=TOPICS.get(code, []), elements=elements,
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
                    at_refs=["AT1", "AT2", "AT3"],
                ))
    return criteria


def construction_materials_testing(dtwd: dict | None = None) -> TrainingPlan:
    if dtwd is None:
        dtwd = extract_units(UNIT_ORDER)

    q = Qualification(
        code="MSL30122", title="Certificate III in Laboratory Skills",
        delivery_period="Semester 2, 2026", cluster="Construction Materials Testing",
        location="East Perth Campus / Northbridge Soil Lab / Canvas + MSLearn",
        mode="Face to Face",
    )
    units = _build_units(dtwd)

    lecturer = Lecturer(
        name="Richard Treasure", phone="62212073",
        email="richard.treasure@nmtafe.wa.edu.au",
        contact_times="See timetable", campus="East Perth / Northbridge",
    )
    resources = Resources(
        student_supply="Casio FX82 (or similar) scientific calculator, clear plastic ruler, "
                       "liquid-resistant covered shoes, laboratory coat, safety glasses.",
        college_supply="CMT Training Manual, CMT Workbook, Canvas, lab equipment.",
    )

    assessments = [
        AssessmentTask(
            id="AT1", title="Written Test",
            description="Written test (Week 11 and Week 18) covering the theory "
                        "and data-processing elements of the unit.",
            due="Weeks 11 and 18", hours="10", covers=UNIT_ORDER,
        ),
        AssessmentTask(
            id="AT2", title="Portfolio (TM6, TM7, TM8)",
            description="Portfolio of the concrete and soil test methods — TM6 "
                        "Particle Size Density, TM7 Concrete Compression, TM8 "
                        "Casagrande Method — submitted across Weeks 7, 8 and 9.",
            due="Weeks 7, 8, 9", hours="15", covers=UNIT_ORDER,
        ),
        AssessmentTask(
            id="AT3", title="Log Book (Excel)",
            description="Excel training log book recording test data, calculations "
                        "and results.",
            due="Week 16", hours="10", covers=["MSL922002", "MSL933009"],
        ),
    ]

    sessions = [
        Session(1, 1, 5, UNIT_ORDER, [], "CMT measurement skills, safety & PPE, BSKB, proportions by mass",
                "Orientation, safety/PPE, BSKB evaluation, proportions by mass (sultana bran)",
                ["CMT Training Manual", "CMT Workbook"], "Canvas quizzes 1-2 + training manual exercises 1-5", 1),
        Session(2, 1, 5, UNIT_ORDER, [], "Calculator skills, SI units, Excel, Vernier callipers (TM1-2)",
                "SI units, recording results, Excel, vernier callipers, percentage calculations (TM1-2)",
                ["CMT Training Manual", "CMT Workbook"], "Canvas quiz 3 + exercises 7-9", 2),
        Session(3, 1, 5, UNIT_ORDER, [], "Standards Australia testing methods, bricks/pavers (TM3)",
                "Standards Australia testing methods, bricks and pavers tests (TM3)",
                ["CMT Training Manual", "CMT Workbook"], "Canvas quiz 4 + exercises 10-20", 2),
        Session(4, 1, 5, ["MSL922002", "MSL933009"], [], "Statistical measures, scientific notation, TM4 Flakiness Index",
                "Statistical measures, scientific notation, aggregate sample prep, TM4 flakiness index test",
                ["CMT Training Manual", "CMT Workbook"], "Canvas quiz 5 + exercises 21-30", 2),
        Session(5, 1, 5, UNIT_ORDER, [], "Significant figures + TM5 Average Least Dimension (ALD)",
                "Significant figures, TM5 average least dimension test",
                ["CMT Training Manual", "CMT Workbook"], "Canvas quizzes 6-8 + exercise 31", 3),
        Session(6, 1, 5, ["MSL922002", "MSL933009"], [], "SI units + AT2 TM6 Particle Size Density (PSD)",
                "SI units system, AT2: TM6 particle size density test",
                ["CMT Training Manual", "CMT Workbook"], "Canvas quizzes 9-12 + exercises 32-35", 2),
        Session(7, 1, 5, UNIT_ORDER, [], "Northbridge soil lab: concrete properties, AT2 TM7 Compression (prep)",
                "Properties of concrete, how it is tested, AT2: TM7 concrete compression (sample preparation)",
                ["CMT Training Manual"], "Canvas quizzes 13-15 + exercises 36-37", 3),
        Session(8, 1, 5, UNIT_ORDER, [], "Prepare sample for TM8 using cone penetrometer",
                "Prepare the sample for TM8 using the cone penetrometer",
                ["CMT Training Manual", "CMT Workbook"], "Canvas quizzes 16-18 + exercises 38-39", 3),
        Session(9, 1, 5, UNIT_ORDER, [], "Northbridge soil lab: AT2 TM8 Casagrande, conversions, area & volume",
                "AT2: TM8 Casagrande method, conversions, area and volume",
                ["CMT Training Manual"], "Canvas quizzes 19-20", 2),
        Session(10, 1, 5, UNIT_ORDER, [], "Northbridge soil lab: AT2 TM7 compression (results), TM9 Moisture, practise",
                "AT2: TM7 concrete compression (collect results), TM9 moisture content test, practise test",
                ["CMT Training Manual"], "Revision for test", 2),
        Session(11, 2, 5, UNIT_ORDER, [], "Collect TM9 moisture results + AT1 Written Test 1",
                "Collect TM9 moisture content results; AT1 written test 1",
                ["CMT Training Manual"], "Revision", 0),
        Session(12, 2, 5, UNIT_ORDER, [], "TM10 PSD (soils), course sieving, moisture content / decantation",
                "TM10 PSD test (soils), course sieving, moisture content test / decantation",
                ["CMT Training Manual", "CMT Workbook"], "Training log book (AT3)", 2),
        Session(13, 2, 5, UNIT_ORDER, [], "TM10 PSD (soils) MC results, decantation, prepare TM11",
                "TM10 PSD soil test, MC results, decantation, prepare for the cone penetrometer test (TM11)",
                ["CMT Training Manual", "CMT Workbook"], "Training log book (AT3)", 2),
        Session(14, 2, 5, UNIT_ORDER, [], "Complete decantation (TM10) + TM11 cone penetrometer test",
                "Complete the decantation process (TM10), TM11 perform cone penetrometer test",
                ["CMT Training Manual", "CMT Workbook"], "Training log book (AT3)", 2),
        Session(15, 2, 5, UNIT_ORDER, [], "TM10 PSD fine sieving, TM11 MC results, prepare TM12",
                "TM10 PSD fine sieving, finalise PSD results, collect TM11 moisture results, prepare for compaction (TM12)",
                ["CMT Training Manual", "CMT Workbook"], "Training log book (AT3)", 2),
        Session(16, 2, 5, UNIT_ORDER, [], "Northbridge soil lab: TM12 MDD compaction test + AT3 Log Book due",
                "TM12 MDD compaction test at the Northbridge soil lab; AT3 log book due",
                ["CMT Training Manual", "CMT Workbook"], "Complete training log book (AT3)", 2),
        Session(17, 2, 5, UNIT_ORDER, [], "Northbridge soil lab: TM12 results, finalise compaction, AT3 due, practise",
                "Collect TM12 moisture results, finalise compaction test results, practise test, AT3 log book due",
                ["CMT Training Manual", "CMT Workbook"], "Revision for test", 3),
        Session(18, 2, 5, UNIT_ORDER, [], "AT1 Written Test 2",
                "AT1 written test 2",
                ["CMT Training Manual"], "Revision", 2),
        Session(19, 2, 5, UNIT_ORDER, [], "Review and resits as necessary",
                "Review and resits as necessary", [], "Resits as required", 2),
        Session(20, 2, 5, UNIT_ORDER, [], "Unit evaluation, review and feedback",
                "Unit evaluation, review and feedback", [], "", 1),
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
            ("Individual", "AT1, AT2 and AT3 are assessed individually."),
            ("Authenticity", "Submissions are checked for authenticity."),
            ("Resit", "Two attempts; re-enrol (R) if the second attempt is not satisfactory."),
        ],
    )

    return TrainingPlan(
        qualification=q, units=units, lecturer=lecturer, resources=resources,
        assessments=assessments, sessions=sessions, mapping=mapping,
        template_version="8.0", last_updated="6/12/2026",
        notes=[
            "Test of the deterministic pipeline against the CMT current LAP.",
            "Blackboard -> Canvas (college LMS change).",
        ],
    )
