"""planner — the Course Training Plan: a data model + template renderers.

The LAP is a *beginning source*, not the authority. This module:
  1. Expresses a course as a structured data model (``TrainingPlan``).
  2. Applies conversational changes to that model (the "transform" stage).
  3. Renders the model into:
       - an updated LAP (filled F122A14 template),
       - a new Learning Resource & Assessment Mapping matrix (filled F122A8 template),
       - (and feeds the existing Canvas MD processor).

Templates are swappable: the renderers locate each table by its header anchor
text and fill the rows, so a reissued F122A14 / F122A8 template works as long
as the header labels stay recognisable.
"""
from __future__ import annotations

from .model import (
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

__all__ = [
    "TrainingPlan",
    "Qualification",
    "Unit",
    "Element",
    "LearningResource",
    "AssessmentTask",
    "Session",
    "CriterionMap",
    "Mapping",
    "Lecturer",
    "Resources",
]
