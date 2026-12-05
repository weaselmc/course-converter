"""render — push a TrainingPlan into swappable DOCX templates (LAP + matrix)."""
from __future__ import annotations

from .lap import render_lap
from .matrix import render_matrix

__all__ = ["render_lap", "render_matrix"]
