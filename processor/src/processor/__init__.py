"""course-converter Processor.

Pipeline: raw docs (PDF/DOCX/PPTX) -> layout extraction -> GPT-4o course
plan -> per-page conversion -> deterministic validation -> ZIP package
(MD files + context.json) consumable by canvas_import.py.
"""

__version__ = "0.1.0"
