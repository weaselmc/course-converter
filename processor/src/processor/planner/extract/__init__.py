"""planner.extract — pull real unit detail (elements/PCs + WA nominal hours)
from the DTWD TPS site (tps.dtwd.wa.gov.au).

DTWD is server-rendered (plain curl works, no bot wall) and — unlike the
national training.gov.au API — carries the WA-specific nominal hours the user
requires. So we get both the elements/performance-criteria wording AND the
nominal hours from the same source.
"""
from .dtwd import extract_unit, extract_units

__all__ = ["extract_unit", "extract_units"]
