# Request and response types for the runs and workflows routes: one RunResult shape for every workflow, so callers handle them all the same way.
from typing import Any, Literal

from pydantic import BaseModel


class RunRequest(BaseModel):
    """Body of POST /workflows/{name}/runs. Send {} to use the workflow's defaults."""

    prompt: str | None = None  # replaces the workflow's instructions
    input: dict[str, Any] | None = None  # validated against the workflow's input_schema; 422 if it doesn't fit


class RunError(BaseModel):
    """Why a run failed. A tool returning "Error: ..." isn't a run failure; it's counted in usage.tool_errors."""

    kind: Literal["model", "limit", "output", "check", "internal"]
    # model: the Claude API call failed. limit: recursion limit, max_tokens cut-off or cost budget hit.
    # output: the result didn't match the workflow's output_schema. check: the answer still failed the workflow's
    # checks after one retry (app/services/checks.py). internal: a bug in the harness.
    message: str


class Usage(BaseModel):
    """What a run cost, counted by its trace."""

    steps: int  # graph node visits
    message_count: int  # messages in the conversation, including tool calls and results
    input_tokens: int  # all input, cached tokens included
    output_tokens: int
    cache_read_tokens: int = 0  # input served from the prompt cache, billed at ~5% of the input price
    cache_write_tokens: int = 0  # input written to the prompt cache, billed at 1.25x
    cost_usd: float | None = None  # what the run cost; None if the model has no price in app/services/pricing.py
    tool_errors: int  # tool results starting with "Error:"
    duration_ms: int


class RunResult(BaseModel):
    """What every run returns, succeeded or failed: whether it finished, its typed result, and why it failed."""

    workflow: str
    run_id: str  # same id in the trace file and LangSmith
    status: Literal["succeeded", "failed"]  # did the run finish; the verdict (bug found or not) lives in output
    output: dict | None = None  # validated against the workflow's output_schema; None if it has none or the run failed
    answer: str | None = None  # Claude's last text, for humans; kept even when the run fails
    error: RunError | None = None  # set only when status is "failed"
    usage: Usage | None = None  # None only if the run failed before it started
    trace_file: str | None = None  # tracelogs/<workflow>/workflow<datetime>.md
    langsmith_run_id: str | None = None  # None when LangSmith tracing is off


class WorkflowInfo(BaseModel):
    """One entry in GET /workflows."""

    name: str
    prompt: str
    tools: list[str]
    input_schema: dict | None = None  # JSON Schema of the input the workflow accepts; None = prompt only
    output_schema: dict | None = None  # JSON Schema of RunResult.output; None = answer only
