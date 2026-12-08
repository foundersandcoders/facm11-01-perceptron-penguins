# Request and response types for the tino log routes (upload, investigate, learn a format), so FastAPI validates and documents them.
from pydantic import BaseModel, Field

FILE_NAME = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$", examples=["cluster_01.log"])


class TinoConfig(BaseModel):
    """Limits the page needs before it uploads anything."""

    max_upload_mb: int


class LogInfo(BaseModel):
    """One log in LOG_DIR. format is None when no known format matches it yet."""

    file_name: str
    size_bytes: int
    lines: int
    format: str | None
    note: str | None = None  # set on upload when something was cleaned up, e.g. stray NUL bytes removed


class UploadLogRequest(BaseModel):
    """Body of POST /tino/logs: the file's text, sent as JSON (the page reads the file in the browser)."""

    file_name: str = FILE_NAME
    content: str


class LogFileRequest(BaseModel):
    """Body of POST /tino/investigate and POST /tino/learn-format."""

    file_name: str = FILE_NAME


class InvestigateResponse(BaseModel):
    """A finished investigation: the report, what Python's checks found in it, and the evidence it was checked against."""

    file_name: str
    answer: str
    checks_passed: bool
    checks: list[str]  # problems report_checks found; empty when it passed
    evidence: dict | None  # analyze_log's output (ids E1.., S1..), or None if the format is unknown
    trace_file: str
    langsmith_run_id: str | None = None


class LearnFormatResponse(BaseModel):
    """A finished tino_log_format run: the format saved (None if it escalated) and Claude's summary."""

    file_name: str
    learned: str | None
    answer: str
    log: LogInfo  # the file again, with its format now detected (or still None)
    trace_file: str
    langsmith_run_id: str | None = None
