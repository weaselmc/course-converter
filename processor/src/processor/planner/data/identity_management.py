"""Identity Management (ICT60220) — the conversational course changes.

Structure (per the operator):
  - 6 x 8h  — AZ-802 (Windows Server Administration)
  - 5 x 3h  — SC-300 (Identity and Access Administrator)
  - 2 x 8h  — project presentation preparation
  - 1 x 8h  — delivery of a project presentation
  - 2 x 8h  — project implementation
  - 1 x 8h  — resit
Total: 17 sessions, 111h in-class, ~17h OOC labs.

Units (DTWD):
  - ICTNWK557: Configure and manage advanced virtual computing environments (35h)
  - ICTCYS604: Implement best practices for identity management (35h)

Labs (out of class, durations from the GitHub repos):
  - AZ-802: 9 labs, 485 min (~8h)
  - SC-300: 29 labs, 525 min (~8.8h)
"""
from __future__ import annotations

from ..model import (
    TrainingPlan, Qualification, Unit, Element,
    LearningResource, AssessmentTask, Session,
    CriterionMap, Mapping, Lecturer, Resources,
)
from ..extract.dtwd import extract_units

UNIT_ORDER = ["ICTNWK557", "ICTCYS604"]

# unit -> (topics, note)
UNIT_TOPICS = {
    "ICTNWK557": (["AZ-802"], "AZ-802 Windows Server Administration"),
    "ICTCYS604": (["SC-300"], "SC-300 Identity and Access Administrator"),
}

TOPIC_TITLES = {
    "AZ-802": "AZ-802 - Microsoft Windows Server Administration",
    "SC-300": "SC-300 - Microsoft Identity and Access Administrator",
}

TOPIC_URLS = {
    "AZ-802": "https://learn.microsoft.com/en-us/training/courses/az-802t00",
    "SC-300": "https://learn.microsoft.com/en-us/training/courses/sc-300t00",
}

LAB_REPOS = {
    "AZ-802": "https://github.com/MicrosoftLearning/AZ-802-Windows-Server-Administrator-Associate/tree/main/Instructions/Labs",
    "SC-300": "https://github.com/MicrosoftLearning/SC-300-Identity-and-Access-Administrator/tree/master/Instructions/Labs",
}

LR_ORDER = ["AZ-802", "SC-300"]


def _build_units(dtwd: dict) -> list[Unit]:
    units = []
    for code in UNIT_ORDER:
        d = dtwd.get(code, {})
        topics, note = UNIT_TOPICS.get(code, ([], ""))
        elements = [
            Element(
                number=e["number"], title=e["title"],
                pcs=[pc["number"] for pc in e["pcs"]],
                pc_texts={pc["number"]: pc["title"] for pc in e["pcs"]},
            )
            for e in d.get("elements", [])
        ]
        units.append(Unit(
            code=code, name=d.get("title", code),
            nominal_hours=d.get("nominal_hours", ""),
            training_url=d.get("detail_url", ""),
            topics=topics, topic_note=note, elements=elements,
        ))
    return units


def _generate_grid(units: list[Unit]) -> list[CriterionMap]:
    topic_to_lr = {t: f"LR{i + 1}" for i, t in enumerate(LR_ORDER)}
    criteria = []
    for u in units:
        for e in u.elements:
            for pc in e.pcs:
                lr_refs = {topic_to_lr.get(t, "LR1"): t for t in u.topics}
                criteria.append(CriterionMap(
                    unit=u.code, element=e.number, pc=pc,
                    pc_text=e.pc_texts.get(pc, ""),
                    lr_refs=lr_refs, at_refs=["AT1", "AT2"],
                ))
    return criteria


def identity_management(dtwd: dict | None = None) -> TrainingPlan:
    if dtwd is None:
        dtwd = extract_units(UNIT_ORDER)

    q = Qualification(
        code="ICT60220", title="Advanced Diploma of Information Technology",
        delivery_period="2026 Semester 2", cluster="Identity Management",
        location="Joondalup / A116 / Canvas, GitHub and MSLearn",
        mode="Face to Face",
    )
    units = _build_units(dtwd)

    lecturer = Lecturer(
        name="Mark Buttsworth", phone="0892331043",
        email="mark.buttsworth@nmtafe.wa.edu.au",
        contact_times="Thursday 10:30-11:30", campus="Joondalup A139",
        photo="WorkProfile.png",
    )
    resources = Resources(
        student_supply="Access to a computer and internet (Canvas), note-taking materials.",
        college_supply="AZ-802 + SC-300 Microsoft Learn lab environments, MSLearn, Canvas, GitHub.",
    )

    assessments = [
        AssessmentTask(
            id="AT1", title="Portfolio – Weekly work",
            description="Weekly work portfolio comprising the AZ-802 and SC-300 "
                        "Microsoft Learn learning paths, their quizzes and the "
                        "associated labs, collected and submitted as a portfolio.",
            due="Week 17", hours="20", covers=UNIT_ORDER + LR_ORDER,
        ),
        AssessmentTask(
            id="AT2", title="Project – Royal Bob's Food Emporium Migration",
            description="Design and deliver a network migration for Royal Bob's "
                        "Food Emporium, incorporating the IM project instructions.",
            due="Week 17", hours="20", covers=UNIT_ORDER,
        ),
    ]

    # ── 17 sessions ──────────────────────────────────────────────────────────
    # AZ-802: 6 x 8h (labs OOC)
    # SC-300: 5 x 3h (labs OOC)
    # Project: 2 prep + 1 presentation + 2 implementation + 1 resit
    sessions = [
        # AZ-802 (6 x 8h)
        Session(1, 1, 8, ["ICTNWK557"], ["ICTNWK557.1"],
                "AZ-802: Introduction + lab environment setup",
                "Course overview, AZ-802 learning path 1, set up the AZ-802 lab environment",
                ["AZ-802"], "LAB_00 Set up the AZ-802 lab environment (45 min)", 1),
        Session(2, 1, 8, ["ICTNWK557"], ["ICTNWK557.1", "ICTNWK557.2"],
                "AZ-802: Identity services + Group Policy + managing Windows Server",
                "AZ-802 learning path 2, Active Directory + Group Policy fundamentals",
                ["AZ-802"], "LAB_01 Identity services + GP (45 min) · LAB_02 Managing Windows Server (45 min)", 1.5),
        Session(3, 1, 8, ["ICTNWK557"], ["ICTNWK557.2"],
                "AZ-802: Virtualization + network infrastructure",
                "AZ-802 learning path 3, Hyper-V + network services",
                ["AZ-802"], "LAB_03 Virtualization (60 min) · LAB_04 Network infrastructure (60 min)", 2),
        Session(4, 1, 8, ["ICTNWK557"], ["ICTNWK557.2"],
                "AZ-802: Azure File Sync + storage solutions",
                "AZ-802 learning path 4, Azure File Sync + storage",
                ["AZ-802"], "LAB_05 Azure File Sync (60 min) · LAB_06 Storage solutions (90 min)", 2.5),
        Session(5, 1, 8, ["ICTNWK557"], ["ICTNWK557.3"],
                "AZ-802: Security + monitoring and troubleshooting",
                "AZ-802 learning path 5, security configuration + monitoring",
                ["AZ-802"], "LAB_07 Security (40 min) · LAB_08 Monitoring + troubleshooting (40 min)", 1.5),
        Session(6, 1, 8, ["ICTNWK557"], ["ICTNWK557.3"],
                "AZ-802: Consolidation + portfolio checkpoint (AT1 part 1)",
                "Review AZ-802 learning paths, submit AT1 portfolio part 1",
                ["AZ-802"], "Submit AT1 portfolio (part 1)", 2),
        # SC-300 (5 x 3h)
        Session(7, 2, 3, ["ICTCYS604"], ["ICTCYS604.1"],
                "SC-300: Identity management fundamentals + user roles",
                "SC-300 module 1, set up lab resources, manage user roles",
                ["SC-300"], "Lab_00 Setup + Lab_01 User roles (30 min) · Lab_02 Tenant properties (15 min) · Lab_03 Licenses (25 min)", 1.5),
        Session(8, 2, 3, ["ICTCYS604"], ["ICTCYS604.1"],
                "SC-300: External collaboration + guest users + federation",
                "SC-300 module 2, external collaboration, guest users, federated IdP",
                ["SC-300"], "Lab_04 External collab (5 min) · Lab_05 Guest users (20 min) · Lab_06 Federated IdP (25 min) · Lab_07 Hybrid identity (60 min)", 1.5),
        Session(9, 2, 3, ["ICTCYS604"], ["ICTCYS604.2"],
                "SC-300: MFA + SSPR + AAD authentication",
                "SC-300 module 3, MFA, SSPR, AAD authentication for VMs",
                ["SC-300"], "Lab_08 MFA (15 min) · Lab_09 SSPR (15 min) · Lab_10 AAD auth VMs (30 min) · Lab_11 PIM roles (10 min)", 1),
        Session(10, 2, 3, ["ICTCYS604"], ["ICTCYS604.2"],
                "SC-300: Conditional access + sign-in risk + Key Vault",
                "SC-300 module 4, conditional access, sign-in risk, Key Vault",
                ["SC-300"], "Lab_12 Smart lockout (5 min) · Lab_13 Conditional access (20 min) · Lab_14 Sign-in risk (10 min) · Lab_15 MFA reg (10 min) · Lab_16 Key Vault (35 min)", 1.5),
        Session(11, 2, 3, ["ICTCYS604"], ["ICTCYS604.3"],
                "SC-300: App registration + access management + portfolio checkpoint",
                "SC-300 module 5, app registration, access reviews, submit AT1 part 2",
                ["SC-300"], "Lab_17-28 (remaining SC-300 labs, ~3h) · Submit AT1 portfolio (part 2)", 3),
        # Project (6 sessions)
        Session(12, 3, 8, ["ICTNWK557", "ICTCYS604"], ["ICTNWK557.1", "ICTCYS604.1"],
                "Project: Presentation preparation 1 — design + scoping",
                "Royal Bob's migration design, scoping, architecture planning",
                ["IM Project Instructions"], "Design document + scoping plan", 4),
        Session(13, 3, 8, ["ICTNWK557", "ICTCYS604"], ["ICTNWK557.2", "ICTCYS604.2"],
                "Project: Presentation preparation 2 — detailed design",
                "Detailed design, lab environment setup, risk assessment",
                ["IM Project Instructions"], "Detailed design document + lab setup", 4),
        Session(14, 3, 8, ["ICTNWK557", "ICTCYS604"], ["ICTNWK557.3", "ICTCYS604.3"],
                "Project: Presentation delivery",
                "Present the migration design to the assessor",
                ["IM Project Instructions"], "Project presentation", 2),
        Session(15, 3, 8, ["ICTNWK557", "ICTCYS604"], ["ICTNWK557.2", "ICTCYS604.2"],
                "Project: Implementation 1 — build + configure",
                "Build the migration in the lab environment, configure identity services",
                ["IM Project Instructions"], "Implementation phase 1", 4),
        Session(16, 3, 8, ["ICTNWK557", "ICTCYS604"], ["ICTNWK557.3", "ICTCYS604.3"],
                "Project: Implementation 2 — validate + document",
                "Validate the migration, document, prepare for assessment",
                ["IM Project Instructions"], "Implementation phase 2 + documentation", 4),
        Session(17, 3, 8, ["ICTNWK557", "ICTCYS604"], ["ICTNWK557.3", "ICTCYS604.3"],
                "Resit — reassessment opportunity",
                "Second attempt for any failed assessment components",
                [], "Resit", 4),
    ]

    criteria = _generate_grid(units)

    mapping = Mapping(
        learning_resources=[
            LearningResource(
                id=f"LR{i + 1}", title=TOPIC_TITLES[t],
                kind="Learning Path + Quiz + Labs",
                origin="learning_path", url=TOPIC_URLS.get(t, ""),
            )
            for i, t in enumerate(LR_ORDER)
        ],
        assessment_tasks=assessments,
        criteria=criteria,
        assessment_conditions=[
            ("Open book / open lab", "Students may use MSLearn, lab environments and reference material."),
            ("Individual", "Both AT1 (Portfolio) and AT2 (Project) are assessed individually."),
            ("Authenticity", "Submissions are checked for authenticity."),
            ("Due date", "Both assessments are due in Week 17."),
        ],
    )

    return TrainingPlan(
        qualification=q, units=units, lecturer=lecturer, resources=resources,
        assessments=assessments, sessions=sessions, mapping=mapping,
        template_version="8.0", last_updated="5/12/2026",
        notes=[
            "Restructured: 6x8h AZ-802 + 5x3h SC-300 + 6 project sessions (17 total).",
            "Labs OOC: AZ-802 ~8h, SC-300 ~8.8h (durations from GitHub lab repos).",
            "Blackboard → Canvas (college LMS change).",
        ],
    )
