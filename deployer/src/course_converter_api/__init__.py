"""course-converter Deployer API.

Wraps the existing canvas_import.py as a stateless FastAPI service:
upload a course package (ZIP) + a Canvas token (header-only) -> import job
-> status + redacted logs. The Canvas token lives only in process memory
for the duration of the job and is never written to disk, logs or URLs.
"""

__version__ = "0.1.0"
