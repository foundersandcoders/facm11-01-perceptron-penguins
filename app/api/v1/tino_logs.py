# /tino routes behind the log investigator page: list and upload logs, learn a format, investigate with checks; thin like every route, the work is in the workflows and services.
import json
from dataclasses import replace
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from langchain_core.messages import BaseMessage, ToolMessage

from app.core.config import settings
from app.schemas.tino_logs import InvestigateResponse, LearnFormatResponse, LogFileRequest, LogInfo, TinoConfig, UploadLogRequest
from app.services.log_analysis import build_evidence, describe_log, list_logs, resolve_log_path, save_log
from app.services.report_checks import check_report, tool_outputs
from app.services.trace_logger import log
from app.workflows import tino_log_format, tino_log_investigator

router = APIRouter()

PAGE = Path(__file__).resolve().parents[2] / "static" / "tino_logs.html"


def _log_path(file_name: str) -> Path:
    try:
        return resolve_log_path(file_name)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(status_code=404, detail=str(e))


async def _run(module, file_name: str) -> tuple[dict, object]:
    """Run a workflow module's WORKFLOW on one file: only its prompt and starting log_file change. 502 with the trace file if it fails."""
    workflow = replace(module.WORKFLOW, prompt=module.make_prompt(file_name))
    if "log_file" in workflow.initial_state:
        workflow = replace(workflow, initial_state={**workflow.initial_state, "log_file": file_name})
    try:
        return await workflow.run()
    except Exception as e:
        raise HTTPException(status_code=502, detail={"error": f"{type(e).__name__}: {e}",
                                                     "trace_file": getattr(e, "trace_file", None)})


def _run_evidence(messages: list[BaseMessage]) -> dict | None:
    """The last analyze_log result in the run, so the page shows what the report was checked against without parsing the file again."""
    for m in reversed(messages):
        if isinstance(m, ToolMessage) and m.name == "analyze_log":
            try:
                evidence = json.loads(m.content)
            except (TypeError, ValueError):
                continue  # an "Error: ..." result
            if isinstance(evidence, dict) and "message_evidence" in evidence:
                return evidence
    return None


@router.get("/ui", include_in_schema=False)
async def page() -> FileResponse:
    """The log investigator page (a prototype for the tino_log_* workflows)."""
    return FileResponse(PAGE, media_type="text/html")


@router.get("/config", response_model=TinoConfig)
async def config() -> TinoConfig:
    """The upload limit (MAX_UPLOAD_MB), so the page checks a file's size before sending it."""
    return TinoConfig(max_upload_mb=settings.max_upload_mb)


@router.get("/logs", response_model=list[LogInfo])
async def logs() -> list[LogInfo]:
    """Every log in LOG_DIR, with its detected format."""
    return [LogInfo(**describe_log(_log_path(name))) for name in list_logs()]


@router.post("/logs", response_model=LogInfo, status_code=201)
async def upload(request: UploadLogRequest) -> LogInfo:
    """Save a log into LOG_DIR. 409 if the name is taken, 422 for unsafe names, archives, binary or oversized files."""
    try:
        path, nuls_removed = save_log(request.file_name, request.content)
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    info = describe_log(path)
    note = f"Removed {nuls_removed:,} stray NUL bytes (usually a write cut off by a crash)." if nuls_removed else None
    log(f"uploaded {info['file_name']}: {info['lines']} lines, format {info['format']}" + (f"; {note}" if note else ""))
    return LogInfo(**info, note=note)


@router.post("/learn-format", response_model=LearnFormatResponse)
async def learn_format(request: LogFileRequest) -> LearnFormatResponse:
    """Run tino_log_format on the file; Python saves the format only if it verifies."""
    _log_path(request.file_name)
    state, trace = await _run(tino_log_format, request.file_name)
    learned = None
    for text in tool_outputs(state["messages"]):
        try:
            result = json.loads(text)
        except ValueError:
            continue
        if isinstance(result, dict) and result.get("saved_as"):
            learned = Path(result["saved_as"]).stem
    return LearnFormatResponse(
        file_name=request.file_name,
        learned=learned,
        answer=state["messages"][-1].text,
        log=LogInfo(**describe_log(_log_path(request.file_name))),
        trace_file=str(trace.path),
        langsmith_run_id=trace.langsmith_run_id,
    )


@router.post("/investigate", response_model=InvestigateResponse)
async def investigate(request: LogFileRequest) -> InvestigateResponse:
    """Run tino_log_investigator on the file, then check its report against the run's own tool results."""
    path = _log_path(request.file_name)
    state, trace = await _run(tino_log_investigator, request.file_name)
    answer = state["messages"][-1].text
    problems = check_report(answer, tool_outputs(state["messages"]))
    evidence = _run_evidence(state["messages"])
    if evidence is None:  # Claude didn't call analyze_log; measure it here instead
        try:
            evidence = build_evidence(path)
        except ValueError:
            evidence = None  # unknown format: the report says so, and the page offers to learn it
    return InvestigateResponse(
        file_name=request.file_name,
        answer=answer,
        checks_passed=not problems,
        checks=problems,
        evidence=evidence,
        trace_file=str(trace.path),
        langsmith_run_id=trace.langsmith_run_id,
    )
