# Local, post-run checks. A workflow owns its verdict; only labels, metrics and tool activity leave the scorer.
from collections.abc import Callable
from dataclasses import dataclass, replace

from langchain_core.messages import AIMessage, ToolMessage
from langsmith import tracing_context
from pydantic import BaseModel, StrictBool, computed_field

from app.core.langgraph import Workflow
from app.schemas.run import RunResult, Usage
from app.services.trace_logger import tool_failed


class ToolResult(BaseModel):
    """One completed tool call, in graph message order. No arguments or result contents."""

    name: str
    failed: bool
    text_chars: int
    stored_chars: int | None = None  # original text size when the model received a receipt


@dataclass(repr=False)
class Evidence:
    """Private inputs to a workflow's scorer, used only while grading one successful run."""

    result: RunResult
    state: dict
    tools: list[ToolResult]

    @property
    def messages(self) -> list:
        return self.state["messages"]

    @property
    def tool_outputs(self) -> list[str]:
        return [m.text for m in self.messages if isinstance(m, ToolMessage)]


class Evaluation(BaseModel):
    workflow: str
    run_id: str
    usage: Usage | None
    tools: list[ToolResult]
    error_kind: str | None
    checks: dict[str, StrictBool]

    @computed_field
    @property
    def passed(self) -> bool:
        return self.error_kind is None and bool(self.checks) and all(self.checks.values())


def tool_results(messages: list) -> list[ToolResult]:
    """A Command can return an unnamed ToolMessage. Match by id even when tools run in parallel."""
    names = {}
    results = []
    for message in messages:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                names[call["id"]] = call["name"]
        elif isinstance(message, ToolMessage):
            results.append(ToolResult(
                name=names.get(message.tool_call_id) or message.name or "unknown",
                failed=tool_failed(message),
                text_chars=len(message.text),
                stored_chars=message.response_metadata.get("stored_chars"),
            ))
    return results


async def evaluate(
    workflow: Workflow,
    score: Callable[[Evidence], dict[str, bool]],
    *,
    input: dict | None = None,
    prompt: str | None = None,
) -> Evaluation:
    """Run once, then score the model-visible evidence. Bad inputs and broken scorers raise to the test runner."""
    local = replace(workflow, reveal_pii_in_answer=False)
    with tracing_context(enabled=False):
        result, state = await local.execute_with_state(input, prompt)
        tools = tool_results(state.get("messages", []))
        checks = score(Evidence(result, state, tools)) if result.status == "succeeded" else {}
    return Evaluation(
        workflow=result.workflow,
        run_id=result.run_id,
        usage=result.usage,
        tools=tools,
        error_kind=result.error.kind if result.error else None,
        checks=checks,
    )
