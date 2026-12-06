"""SOC Design (ICTCYS612) — cluster training plan, with the SC-500 shift.

Curriculum change: the Azure Security Engineer track (AZ-500, formerly sessions 1-7)
shifts to SC-500 ("Implement end-to-end security controls for cloud and AI workloads").
The SC-100 track (Microsoft Cybersecurity Architect, sessions 8-15) is kept unchanged,
as are the Royal Bob's Food Emporium project sessions 16-18.

  - 18 sessions x 3h (54h in-class + 42h out-of-class = 96h)
  - Unit: ICTCYS612 (Design and implement virtualised cyber security infrastructure)
  - AT1: Portfolio (weekly work) — Week 17
  - AT2: Project (Royal Bob's Food Emporium) — Week 17
  - Lecturer: Mark Buttsworth
  - Blackboard -> Canvas (college LMS change)
"""
from __future__ import annotations

from ..model import (
    TrainingPlan, Qualification, Unit, Element,
    LearningResource, AssessmentTask, Session,
    CriterionMap, Mapping, Lecturer, Resources,
)
from ..extract.dtwd import extract_units

UNIT_ORDER = ["ICTCYS612"]

# SC-500 "Implement end-to-end security controls for cloud and AI workloads"
# (successor to AZ-500 Azure Security Engineer).
SC500_LEARN = "https://learn.microsoft.com/en-us/credentials/certifications/cloud-ai-security-engineer-associate"
SC500_TOPICS = [
    "Manage identity, access, and governance",
    "Secure storage, databases, and networking",
    "Secure compute",
    "Manage and monitor security posture",
]

# SC-100 "Microsoft Cybersecurity Architect" (design-level) — kept.
SC100_LEARN = "https://learn.microsoft.com/en-us/credentials/certifications/microsoft-cybersecurity-architect"
SC100_TOPICS = [
    "Design solutions that align with security best practices",
    "Design security operations, identity, and compliance",
    "Design security solutions for applications and data",
    "Design solutions for infrastructure",
]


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
            topics=SC500_TOPICS + SC100_TOPICS, elements=elements,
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
                    lr_refs={"LR1": "SC-500 / SC-100 Learn paths",
                             "LR2": "Royal Bob's project materials"},
                    at_refs=["AT1", "AT2"],
                ))
    return criteria


def soc_design(dtwd: dict | None = None) -> TrainingPlan:
    if dtwd is None:
        dtwd = extract_units(UNIT_ORDER)

    q = Qualification(
        code="ICT60220", title="Advanced Diploma of Information Technology (Cyber Security)",
        delivery_period="Semester 1, 2026", cluster="SOC Design",
        location="Joondalup A139 / Canvas + Microsoft Learn",
        mode="Face to Face",
    )
    units = _build_units(dtwd)

    lecturer = Lecturer(
        name="Mark Buttsworth", phone="0892331043",
        email="mark.buttsworth@nmtafe.wa.edu.au",
        contact_times="Thursday 11:00-12:00", campus="Joondalup",
    )
    resources = Resources(
        student_supply="Laptop, internet access, Microsoft Learn account.",
        college_supply="Canvas, Royal Bob's project materials, Azure/Entra free tier.",
    )

    assessments = [
        AssessmentTask(
            id="AT1", title="Portfolio — Weekly work",
            description="Weekly SC-500 / SC-100 Learn-path work (labs, case studies, "
                        "and notes) collected as a portfolio.",
            due="Week 17", hours="42", covers=UNIT_ORDER,
        ),
        AssessmentTask(
            id="AT2", title="Project — Royal Bob's Food Emporium",
            description="Design and implement the virtualised cyber security "
                        "infrastructure for Royal Bob's Food Emporium.",
            due="Week 17", hours="10", covers=UNIT_ORDER,
        ),
    ]

    sessions = [
        # S1-7: SC-500 (was AZ-500) — implement end-to-end security controls.
        Session(1, 1, 3, UNIT_ORDER, [], "SC-500 LP1: Manage identity & access — PIM, conditional access, MFA",
                "Implement identity and access controls: Privileged Identity Management, "
                "conditional access, MFA, and Key Vault secrets.",
                [SC500_LEARN], "SC-500 LP1 Module 1-2 labs (OOC)", 6),
        Session(2, 1, 3, UNIT_ORDER, [], "SC-500 LP1: managed identities, OAuth, RBAC, resource locks",
                "Implement managed identities, OAuth flows, role-based access control, "
                "and resource locks.",
                [SC500_LEARN], "SC-500 LP1 Module 3-4 labs (OOC)", 6),
        Session(3, 1, 3, UNIT_ORDER, [], "SC-500 LP2: NSGs, ASGs, VNet, VPN, Private Link, Azure Firewall",
                "Secure storage, databases and networking: NSGs, ASGs, VNet peering, "
                "VPN, Private Link and Azure Firewall.",
                [SC500_LEARN], "SC-500 LP2 Module 1-3 labs (OOC)", 6),
        Session(4, 1, 3, UNIT_ORDER, [], "SC-500 LP3: secure compute — VMs, Bastion, JIT, Azure Arc, Defender for Servers",
                "Secure compute: harden VMs, Bastion, just-in-time access, Azure Arc "
                "and Defender for Servers.",
                [SC500_LEARN], "SC-500 LP3 Module 1-2 labs (OOC)", 6),
        Session(5, 1, 3, UNIT_ORDER, [], "SC-500 LP3: containers — AKS, ACR, Functions, Logic Apps, App Service",
                "Secure compute: container registries (ACR), AKS, Functions, Logic Apps "
                "and App Service.",
                [SC500_LEARN], "SC-500 LP3 Module 3-4 labs (OOC)", 6),
        Session(6, 1, 3, UNIT_ORDER, [], "SC-500 LP4: Defender for Cloud, CSPM, compliance",
                "Manage and monitor security posture: Defender for Cloud, CSPM and "
                "compliance management.",
                [SC500_LEARN], "SC-500 LP4 Module 1-2 labs (OOC)", 6),
        Session(7, 1, 3, UNIT_ORDER, [], "SC-500 LP4: Microsoft Sentinel, Security Copilot",
                "Manage and monitor security posture: Microsoft Sentinel and Security "
                "Copilot.",
                [SC500_LEARN], "SC-500 LP4 Module 3-4 labs (OOC)", 6),
        # S8-15: SC-100 (kept) — Microsoft Cybersecurity Architect (design-level).
        Session(8, 1, 3, UNIT_ORDER, [], "SC-100 LP1: best-practice design — Modules 1-2, Case Studies 1A/1B/2",
                "Design solutions that align with security best practices (SC-100 LP1 "
                "Modules 1-2, case studies 1A, 1B and 2).",
                [SC100_LEARN], "SC-100 LP1 Modules 1-2 + CS 1A/1B/2 (OOC)", 6),
        Session(9, 1, 3, UNIT_ORDER, [], "SC-100 LP1: best-practice design — Modules 3-4, Case Studies 3-4",
                "Continue best-practice design (SC-100 LP1 Modules 3-4, case studies 3 and 4).",
                [SC100_LEARN], "SC-100 LP1 Modules 3-4 + CS 3/4 (OOC)", 6),
        Session(10, 1, 3, UNIT_ORDER, [], "SC-100 LP2: SecOps, identity & compliance — Modules 1-2, CS 5-6",
                "Design security operations, identity and compliance (SC-100 LP2 "
                "Modules 1-2, case studies 5 and 6).",
                [SC100_LEARN], "SC-100 LP2 Modules 1-2 + CS 5/6 (OOC)", 6),
        Session(11, 1, 3, UNIT_ORDER, [], "SC-100 LP2: SecOps, identity & compliance — Modules 3-4, CS 8",
                "Continue SecOps/identity/compliance (SC-100 LP2 Modules 3-4, case study 8).",
                [SC100_LEARN], "SC-100 LP2 Modules 3-4 + CS 8 (OOC)", 6),
        Session(12, 1, 3, UNIT_ORDER, [], "SC-100 LP3: applications & data — Modules 1-2, CS 10",
                "Design security for applications and data (SC-100 LP3 Modules 1-2, "
                "case study 10).",
                [SC100_LEARN], "SC-100 LP3 Modules 1-2 + CS 10 (OOC)", 6),
        Session(13, 1, 3, UNIT_ORDER, [], "SC-100 LP3: applications & data — Module 3, CS 11 + LP4 Module 1, CS 12",
                "Continue applications/data (SC-100 LP3 Module 3, case study 11) and "
                "begin infrastructure (LP4 Module 1, case study 12).",
                [SC100_LEARN], "SC-100 LP3 Module 3 + CS 11, LP4 Module 1 + CS 12 (OOC)", 6),
        Session(14, 1, 3, UNIT_ORDER, [], "SC-100 LP4: infrastructure — Modules 2-3, CS 13-14",
                "Design solutions for infrastructure (SC-100 LP4 Modules 2-3, case "
                "studies 13 and 14).",
                [SC100_LEARN], "SC-100 LP4 Modules 2-3 + CS 13/14 (OOC)", 6),
        Session(15, 1, 3, UNIT_ORDER, [], "SC-100 LP4: infrastructure — Module 4 + final case study",
                "Complete infrastructure design (SC-100 LP4 Module 4 and final case "
                "study).",
                [SC100_LEARN], "SC-100 LP4 Module 4 + CS (OOC)", 6),
        # S16-18: Royal Bob's Food Emporium project.
        Session(16, 1, 3, UNIT_ORDER, [], "Project — Royal Bob's Food Emporium",
                "Design and implement the virtualised cyber security infrastructure "
                "for Royal Bob's Food Emporium.",
                ["https://github.com/nm-tafe/RoyalBobFoodEmporium"], "Project design & build (OOC)", 4),
        Session(17, 1, 3, UNIT_ORDER, [], "Project — submission (AT1 + AT2 due)",
                "Submit the project and the weekly-work portfolio (AT1 and AT2 due).",
                ["https://github.com/nm-tafe/RoyalBobFoodEmporium"], "Project finalisation", 2),
        Session(18, 1, 3, UNIT_ORDER, [], "Project — resubmission & feedback",
                "Resubmissions as required and feedback on the project.",
                [], "", 2),
    ]

    criteria = _generate_grid(units)
    mapping = Mapping(
        learning_resources=[
            LearningResource(id="LR1", title="SC-500 / SC-100 Microsoft Learn paths",
                             kind="Microsoft Learn", url="", origin="url"),
            LearningResource(id="LR2", title="Royal Bob's Food Emporium project materials",
                             kind="Project", url="https://github.com/nm-tafe/RoyalBobFoodEmporium",
                             origin="url"),
        ],
        assessment_tasks=assessments,
        criteria=criteria,
        assessment_conditions=[
            ("Open book / Open Lab", "Students may use the Learn paths and documentation."),
            ("Individual", "AT1 and AT2 are assessed individually."),
            ("Authenticity", "Submissions are checked for authenticity."),
            ("Resit", "Two attempts; resubmission in the final session."),
        ],
    )

    return TrainingPlan(
        qualification=q, units=units, lecturer=lecturer, resources=resources,
        assessments=assessments, sessions=sessions, mapping=mapping,
        template_version="8.0", last_updated="6/12/2026",
        notes=[
            "SC-500 shift: the AZ-500 track (sessions 1-7) becomes SC-500; SC-100 "
            "(sessions 8-15) is kept unchanged; project sessions 16-18 unchanged.",
            "Blackboard -> Canvas (college LMS change).",
        ],
    )
