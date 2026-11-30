# course-converter — Deployer + Processor image (Azure App Service, Linux)
FROM mcr.microsoft.com/cdn/python:3.11-bullseye

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 1) processor pipeline (DI + OpenAI extraction/conversion)
COPY processor/ ./processor/
COPY prompts/ ./prompts/
RUN pip install --no-cache-dir ./processor

# 2) deployer API (wraps canvas_import.py)
COPY deployer/ ./deployer/
RUN pip install --no-cache-dir ./deployer

# 3) your import script + its deps (markdown, requests)
COPY deployer/vendor/canvas_import.py /app/vendor/canvas_import.py
RUN pip install --no-cache-dir markdown requests

ENV CANVAS_IMPORT_SCRIPT=/app/vendor/canvas_import.py \
    PROMPT_DIR=/app/prompts \
    PORT=8000

EXPOSE 8000
CMD ["uvicorn", "course_converter_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
