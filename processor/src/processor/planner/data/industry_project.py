"""Industry Project (ICT50220) — beginning source + the conversational changes.

The unit detail (elements, performance-criteria wording, and the WA-specific
nominal hours) is pulled live from DTWD via ``planner.extract.dtwd``. The
domain knowledge that stays with the course author is:
  * which units, and which Microsoft learning-path topics each unit maps onto
    (the many-to-many unit<->cert relationship),
  * the session structure (19 x 8h in 2 parts) and the two assessments.

The mapping grid is then generated automatically: every performance criterion
of a unit is mapped onto the learning-resource columns that unit draws from,
plus the assessment tasks. Change the unit<->topic map or the unit set and the
LAP + matrix both update.
"""
from __future__ import annotations

from ..model import (
    TrainingPlan,
    Qualification,
    Unit,
    Element,
    LearningResource,
    AssessmentTask,
    Session,
    CriterionMap,
    Mapping,
    Lecturer,
    Resources,
)
from ..extract.dtwd import extract_units

# ---- the domain knowledge (course-author supplied) -------------------------
UNIT_ORDER = ["ICTNWK557", "ICTNWK529", "ICTNWK536"]

# unit -> (topics it draws from, note). These topics are the learning resources.
UNIT_TOPICS = {
    "ICTNWK557": (["AZ-802"], "parts of AZ-802"),
    "ICTNWK529": (["AZ-802", "SC-401", "MS-721"], "across all of them"),
    "ICTNWK536": (["SC-401", "MS-721"], "SC-401 and MS-721"),
}

TOPIC_TITLES = {
    "AZ-802": "AZ-802 - Microsoft Azure Network Infrastructure",
    "SC-401": "SC-401 - Microsoft Security Operations",
    "MS-721": "MS-721 - Microsoft Identity and Access",
}

# learning resources are the learning-path topics, in a stable LR1..LRn order
LR_ORDER = ["AZ-802", "SC-401", "MS-721"]

# Microsoft Learn course URLs (the "learning path" each LR maps onto)
TOPIC_URLS = {
    "AZ-802": "https://learn.microsoft.com/en-us/training/courses/az-802t00",
    "SC-401": "https://learn.microsoft.com/en-us/training/courses/sc-401t00",
    "MS-721": "https://learn.microsoft.com/en-us/training/courses/ms-721t00",
}


def _build_units(dtwd: dict) -> list[Unit]:
    units = []
    for code in UNIT_ORDER:
        d = dtwd.get(code, {})
        topics, note = UNIT_TOPICS.get(code, ([], ""))
        elements = []
        for e in d.get("elements", []):
            elements.append(Element(
                number=e["number"],
                title=e["title"],
                pcs=[pc["number"] for pc in e["pcs"]],
                pc_texts={pc["number"]: pc["title"] for pc in e["pcs"]},
            ))
        units.append(Unit(
            code=code,
            name=d.get("title", code),
            nominal_hours=d.get("nominal_hours", ""),
            training_url=d.get("detail_url", ""),
            topics=topics,
            topic_note=note,
            elements=elements,
        ))
    return units


def _generate_grid(units: list[Unit], assessments: list[AssessmentTask]) -> list[CriterionMap]:
    """Each PC -> the LR columns its unit draws from + the assessment tasks.

    All criteria are evidenced by AT1 (Portfolio); the project units are also
    evidenced by AT2.
    """
    project_units = set(UNIT_ORDER)  # all three feed the industry project
    criteria = []
    for u in units:
        for e in u.elements:
            for pc in e.pcs:
                # map each topic to its actual LR id (LR_ORDER position), not by enumerate position
                topic_to_lr = {t: f"LR{i + 1}" for i, t in enumerate(LR_ORDER)}
                lr_refs = {topic_to_lr.get(t, f"LR{i + 1}"): t for i, t in enumerate(u.topics)}
                at_refs = ["AT1", "AT2"] if u.code in project_units else ["AT1"]
                criteria.append(CriterionMap(
                    unit=u.code,
                    element=e.number,
                    pc=pc,
                    pc_text=e.pc_texts.get(pc, ""),
                    lr_refs=lr_refs,
                    at_refs=at_refs,
                ))
    return criteria


def industry_project(dtwd: dict | None = None) -> TrainingPlan:
    if dtwd is None:
        dtwd = extract_units(UNIT_ORDER)

    q = Qualification(
        code="ICT50220",
        title="Diploma of Information Technology",
        delivery_period="2026 Semester 2",
        cluster="Industry Project",
        location="Joondalup / A116 / Blackboard, GitHub and MSLearn",
        mode="Face to Face",
    )

    units = _build_units(dtwd)

    lecturer = Lecturer(
        name="Mark Buttsworth",
        phone="0892331043",
        email="mark.buttsworth@nmtafe.wa.edu.au",
        contact_times="Thursday 10:30-11:30",
        campus="Joondalup A139",
    )

    resources = Resources(
        student_supply="Access to a computer and internet (LMS/Canvas), note-taking materials, printing/photocopying credit.",
        college_supply="AZ-802 / SC-401 / MS-721 Microsoft Learn lab environments, MSLearn, Blackboard and GitHub.",
    )

    assessments = [
        AssessmentTask(
            id="AT1",
            title="Portfolio",
            description="Weekly work portfolio. Comprises the AZ-802, SC-401 and MS-721 "
                        "Microsoft Learn learning paths, their quizzes and the associated "
                        "labs, collected and submitted as a portfolio.",
            due="Week 19",
            hours="12",
            covers=UNIT_ORDER + LR_ORDER,
        ),
        AssessmentTask(
            id="AT2",
            title="Project - Royal Bob's Food Emporium Migration",
            description="Industry project: design and deliver a network migration for "
                        "Royal Bob's Food Emporium, incorporating the ICTNWK536 project "
                        "instructions so all three unit objectives are met.",
            due="Week 19",
            hours="16",
            covers=UNIT_ORDER,
        ),
    ]

    # 19 x 8h in 2 parts (the session plan stays author-supplied)
    sessions = [
        Session(1, 1, 8, ["ICTNWK529", "ICTNWK557"], ["ICTNWK529.1"], "Course introduction, units, assessments and the AZ-802 foundation", "Setup of MSLearn/GitHub; AZ-802 fundamentals", ["AZ-802"], "AZ-802 LP 1 + quiz", 4),
        Session(2, 1, 8, ["ICTNWK529", "ICTNWK557"], ["ICTNWK557.1"], "AZ-802 learning path 2", "Lab: virtual network + subnets (ICTNWK557 el.1)", ["AZ-802"], "AZ-802 LP 2 + quiz + lab", 4),
        Session(3, 1, 8, ["ICTNWK529", "ICTNWK557"], ["ICTNWK557.1", "ICTNWK557.2"], "AZ-802 learning path 3", "Lab: storage + security (ICTNWK557 el.2)", ["AZ-802"], "AZ-802 LP 3 + quiz + lab", 4),
        Session(4, 1, 8, ["ICTNWK529", "ICTNWK557"], ["ICTNWK557.2", "ICTNWK557.3"], "AZ-802 learning path 4", "Lab: secure virtual environment (ICTNWK557 el.3)", ["AZ-802"], "AZ-802 LP 4 + quiz + lab", 4),
        Session(5, 1, 8, ["ICTNWK529"], ["ICTNWK529.1", "ICTNWK529.2"], "AZ-802 learning path 5 + complex network design", "Network design + security strategy (ICTNWK529 el.1-2)", ["AZ-802"], "AZ-802 LP 5 + quiz + lab", 4),
        Session(6, 1, 8, ["ICTNWK529"], ["ICTNWK529.2", "ICTNWK529.3"], "AZ-802 labs consolidation + complex network install", "Install + configure complex network (ICTNWK529 el.3)", ["AZ-802"], "AZ-802 LP 6 + quiz + lab", 4),
        Session(7, 1, 8, ["ICTNWK529", "ICTNWK536"], ["ICTNWK536.1"], "SC-401 fundamentals + enterprise communication planning", "Security operations intro; enterprise comms planning (ICTNWK536 el.1)", ["SC-401"], "SC-401 LP 1 + quiz", 4),
        Session(8, 1, 8, ["ICTNWK529", "ICTNWK536"], ["ICTNWK536.1", "ICTNWK529.4"], "SC-401 learning path 2 + integrated network services", "Lab: threat detection; integrated services (ICTNWK529 el.4)", ["SC-401"], "SC-401 LP 2 + quiz + lab", 4),
        Session(9, 1, 8, ["ICTNWK529", "ICTNWK536"], ["ICTNWK536.2"], "SC-401 learning path 3 + implement enterprise comms", "Lab: incident response; implement comms (ICTNWK536 el.2)", ["SC-401"], "SC-401 LP 3 + quiz + lab", 4),
        Session(10, 1, 8, ["ICTNWK529", "ICTNWK536"], ["ICTNWK529.6"], "SC-401 labs + portfolio checkpoint (AT1 part 1)", "Manage + support complex network (ICTNWK529 el.6); submit AT1 part 1", ["AZ-802", "SC-401"], "Submit AT1 portfolio (part 1)", 2),
        Session(11, 2, 8, ["ICTNWK529", "ICTNWK536"], ["ICTNWK529.7"], "SC-401 learning path 4 + test network functionality", "Lab: security analytics; test + sign-off (ICTNWK529 el.7)", ["SC-401"], "SC-401 LP 4 + quiz + lab", 4),
        Session(12, 2, 8, ["ICTNWK536"], ["ICTNWK536.1", "ICTNWK536.3"], "MS-721 fundamentals + enterprise comms testing", "Identity & access intro; test enterprise comms (ICTNWK536 el.3)", ["MS-721"], "MS-721 LP 1 + quiz", 4),
        Session(13, 2, 8, ["ICTNWK536"], ["ICTNWK529.5"], "MS-721 learning path 2 + voice/video comms", "Lab: conditional access; voice/video (ICTNWK529 el.5)", ["MS-721"], "MS-721 LP 2 + quiz + lab", 4),
        Session(14, 2, 8, ["ICTNWK536"], ["ICTNWK536.3"], "MS-721 learning path 3 + labs", "Lab: identity governance; monitor enterprise comms", ["MS-721"], "MS-721 LP 3 + quiz + lab", 4),
        Session(15, 2, 8, ["ICTNWK529", "ICTNWK536"], ["ICTNWK536.3", "ICTNWK529.6"], "MS-721 labs consolidation + portfolio checkpoint (AT1 part 2)", "Consolidate SC-401 + MS-721; submit AT1 part 2", ["SC-401", "MS-721"], "Submit AT1 portfolio (part 2)", 2),
        Session(16, 2, 8, ["ICTNWK529", "ICTNWK557", "ICTNWK536"], ["ICTNWK529.1", "ICTNWK557.1", "ICTNWK536.1"], "Project (AT2): Royal Bob's migration design", "Design presentation + migration plan; ICTNWK536 project brief", ["ICTNWK536 project instructions"], "Project design + plan", 4),
        Session(17, 2, 8, ["ICTNWK529", "ICTNWK557", "ICTNWK536"], ["ICTNWK529.3", "ICTNWK557.2", "ICTNWK536.2"], "Project (AT2): migration build", "Build + test the migration in the lab environment", ["ICTNWK536 project instructions"], "Project build", 4),
        Session(18, 2, 8, ["ICTNWK529", "ICTNWK557", "ICTNWK536"], ["ICTNWK529.7", "ICTNWK557.3"], "Project (AT2): validation + documentation", "Validate, document, prepare for assessment", ["ICTNWK536 project instructions"], "Project documentation", 4),
        Session(19, 2, 8, ["ICTNWK529", "ICTNWK557", "ICTNWK536"], ["ICTNWK529.7"], "Project (AT2): presentation + submission", "Present the migration; submit the project", ["ICTNWK536 project instructions"], "AT2 submission", 2),
    ]

    criteria = _generate_grid(units, assessments)

    mapping = Mapping(
        learning_resources=[
            LearningResource(
                id=f"LR{i + 1}",
                title=TOPIC_TITLES[t],
                kind="Learning Path + Quiz + Labs",
                origin="learning_path",
                url=TOPIC_URLS.get(t, ""),
            )
            for i, t in enumerate(LR_ORDER)
        ],
        assessment_tasks=assessments,
        criteria=criteria,
        assessment_conditions=[
            ("Open book / open lab", "Students may use MSLearn, lab environments and reference material."),
            ("Individual", "Both AT1 (Portfolio) and AT2 (Project) are assessed individually."),
            ("Authenticity", "Submissions are checked for authenticity; a statement of authenticity is required."),
            ("Due date", "Both assessments are due in Week 19; late submission per College policy."),
        ],
    )

    return TrainingPlan(
        qualification=q,
        units=units,
        lecturer=lecturer,
        resources=resources,
        assessments=assessments,
        sessions=sessions,
        mapping=mapping,
        template_version="8.0",
        last_updated="5/12/2026",
        notes=[
            "Restructured from the Industry Project beginning source (BSBXTW401 + ICTNWK529, 18x4h, AZ-801).",
            "Now 3 units (ICTNWK557/529/536), 19x8h in 2 parts, AZ-802 + SC-401 + MS-721 content.",
            "Unit elements/PCs + WA nominal hours pulled from DTWD; mapping grid auto-generated from the unit<->topic map.",
        ],
    )
