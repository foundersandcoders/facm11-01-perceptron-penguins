# Workflow dataclass bundling state, tools, prompt and typed input/output, so a new workflow is config, not new graph code.
import time
from dataclasses import dataclass, field
from uuid import uuid4

import anthropic
from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError
from langsmith import get_current_run_tree, get_tracing_context, traceable, tracing_context
from pydantic import BaseModel

from app.core.config import settings
from app.core.monitoring import langsmith_enabled, langsmith_project
from app.schemas.run import RunError, RunResult, Usage
from app.services.pii_vault import PiiVault, current_vault
from app.services.result_store import ResultStore, current_store
from app.services.trace_logger import TraceLogger, current_trace

from .graph import build_agent


@dataclass
class Workflow:
    """One workflow: which state, which tools and which prompt to run the shared loop with."""

    name: str
    state_schema: type  # e.g. AgentState or ZimState, from app/schemas/graph.py
    tools: list  # the @tool functions this workflow may use, from app/core/langgraph/tools/
    prompt: str  # the default instructions, sent as the user message
    initial_state: dict = field(default_factory=dict)  # starting values for fields other than messages
    model_name: str | None = None  # None = settings.default_model
    recursion_limit: int | None = None  # None = settings.recursion_limit
    input_schema: type[BaseModel] | None = None  # typed input, appended to the prompt as JSON; None = prompt only
    output_schema: type[BaseModel] | None = None  # typed result, filled by the respond node; None = answer only
    max_cost_usd: float | None = None  # stop the run once it has cost more; None = settings.max_cost_usd
    system_prompt: str | None = None  # sent as a system message on every run, even with a custom prompt
    tokenise_pii: bool = False  # opt-in: Claude, trace files and the answer see tokens; real values only go to LangSmith
    reveal_pii_in_answer: bool = False  # with tokenise_pii: RunResult answer and output get real values (Claude and logs don't)
    max_tool_result_chars: int | None = None  # bigger tool results are stored, Claude reads parts; None = settings, 0 = off

    def build(self):
        """Compile this workflow's graph."""
        return build_agent(self.state_schema, self.tools, self.model_name, self.output_schema, tokenise=self.tokenise_pii,
                           result_tools=self.result_limit > 0)

    @property
    def result_limit(self) -> int:
        """The most characters one tool result may put in the context; 0 = no limit."""
        return self.max_tool_result_chars if self.max_tool_result_chars is not None else settings.max_tool_result_chars

    def render_prompt(self, input: dict | None = None, prompt: str | None = None) -> str:
        """The user message: the instructions (prompt or the default), then the validated input as JSON.

        Raises ValueError (pydantic's ValidationError is one) when input doesn't fit, so callers can answer 422.
        """
        instructions = prompt or self.prompt
        if self.input_schema is None:
            if input is not None:
                raise ValueError(f"Workflow '{self.name}' takes no input; send a prompt instead.")
            return instructions

        data = self.input_schema.model_validate(input or {})  # {} = all defaults
        return f"{instructions}\n\nInput:\n```json\n{data.model_dump_json(indent=2)}\n```"

    async def execute(self, input: dict | None = None, prompt: str | None = None) -> RunResult:
        """Run the workflow and return a RunResult, succeeded or failed. Only bad input raises (ValueError)."""
        result, _ = await self.execute_with_state(input, prompt)
        return result

    async def execute_with_state(self, input: dict | None = None, prompt: str | None = None) -> tuple[RunResult, dict]:
        """Same execution, with private graph state for local evaluators. Never send state through the API."""
        user_prompt = self.render_prompt(input, prompt)  # before the run, so bad input costs nothing

        try:
            state, trace = await self.run(user_prompt)
        except Exception as e:  # run() already wrote the failure to the trace
            state = getattr(e, "final_state", None) or {}
            return self._result(getattr(e, "trace", None), state, _classify(e)), state

        return self._result(trace, state, self._outcome(state)), state

    def _outcome(self, state: dict) -> RunError | None:
        """Why a run whose graph finished still failed, or None if it succeeded."""
        if state["messages"][-1].response_metadata.get("stop_reason") == "max_tokens":
            return RunError(kind="limit", message="Claude's answer was cut off at max_tokens.")
        if self.output_schema and state.get("output") is None:
            return RunError(kind="output", message=state.get("output_error") or "No structured result.")
        return None

    def _result(self, trace: TraceLogger | None, state: dict | None, error: RunError | None) -> RunResult:
        """Assemble the RunResult from whatever the run got to."""
        messages = (state or {}).get("messages", [])
        usage = None
        if trace:
            usage = Usage(
                steps=trace.step,
                message_count=len(messages),
                input_tokens=trace.input_tokens,
                output_tokens=trace.output_tokens,
                tool_errors=trace.tool_errors,
                duration_ms=int((time.monotonic() - trace.started) * 1000),
                cache_read_tokens=trace.cache_read_tokens,
                cache_write_tokens=trace.cache_write_tokens,
                cost_usd=trace.cost_usd,
            )
        revealed = self.reveal_pii_in_answer and "answer" in (state or {})  # run() swapped the real values back in
        return RunResult(
            workflow=self.name,
            run_id=trace.run_id if trace else str(uuid4()),
            status="failed" if error else "succeeded",
            output=None if error else (state or {}).get("output"),
            answer=state["answer"] if revealed else _last_claude_text(messages),
            error=error,
            usage=usage,
            trace_file=str(trace.path) if trace else None,
            langsmith_run_id=trace.langsmith_run_id if trace else None,
        )

    async def run(self, prompt: str | None = None) -> tuple[dict, TraceLogger]:
        """Run the workflow to END, logging every step, and return the final state (tokenised answer; with
        reveal_pii_in_answer, a real-value "answer" and output) and its trace.

        Traced to LangSmith as a parent run (id = langsmith_run_id) whose input is the real prompt and whose output is
        the real answer and the token map; the graph run under it, like everything else, only has tokens.
        """
        vault = PiiVault() if self.tokenise_pii else None
        vault_token = current_vault.set(vault)
        store_token = current_store.set(ResultStore(self.result_limit) if self.result_limit > 0 else None)
        try:
            return await self._run(prompt or self.prompt, vault)
        finally:
            current_vault.reset(vault_token)  # the real values are dropped with the vault
            current_store.reset(store_token)  # and the stored tool results with the store

    async def _run(self, real_prompt: str, vault: PiiVault | None) -> tuple[dict, TraceLogger]:
        agent = self.build()
        prompt = vault.tokenise(real_prompt) if vault else real_prompt
        system_prompt = vault.tokenise(self.system_prompt) if vault and self.system_prompt else self.system_prompt
        system = [("system", system_prompt)] if system_prompt else []
        typed = {"output": None, "output_error": None} if self.output_schema else {}
        state = {**self.initial_state, **typed, "messages": [*system, ("user", prompt)]}
        limit = self.recursion_limit or settings.recursion_limit
        model = self.model_name or settings.default_model
        run_id = uuid4()  # same id in the trace file and LangSmith, so one finds the other
        project = langsmith_project(self.name)
        langsmith = (project, str(run_id)) if langsmith_enabled() and get_tracing_context()["enabled"] is not False else None
        trace = TraceLogger(self.name, prompt, model, self.initial_state, langsmith, system_prompt)
        trace.run_id = str(run_id)

        # The graph runs under one LangSmith run per workflow call (below), so it only needs a name of its own
        config = {"recursion_limit": limit, "run_name": f"{self.name} graph"}
        metadata = {"workflow": self.name, "model": model, "trace_file": str(trace.path)}

        final_state = state
        max_cost = self.max_cost_usd if self.max_cost_usd is not None else settings.max_cost_usd

        async def stream() -> None:
            """Run the graph to END, logging each step; stop at the cost budget."""
            nonlocal final_state
            if max_cost is not None and trace.cost_usd is None:
                raise LookupError(f"No price for '{model}' in app/services/pricing.py, so max_cost_usd can't be checked.")
            # "updates" = what each node returned (for the trace); "values" = the full state after it
            async for mode, chunk in agent.astream(state, config=config, stream_mode=["updates", "values"]):
                if mode == "updates":
                    for node, update in chunk.items():
                        trace.log_update(node, update)
                else:
                    final_state = chunk
                    # checked after each graph step, so a run can go over by one step: one Claude call, two if respond retries
                    if max_cost is not None and trace.cost_usd > max_cost:
                        raise RunLimitExceeded(f"Spent ${trace.cost_usd:.4f}, over the ${max_cost:g} budget (max_cost_usd).")

        # The LangSmith run for this call: a no-op when tracing is off. Real prompt in; real answer, output and token map
        # out. Marks itself failed the way RunResult will, because LangSmith only sees exceptions and would show an
        # output or limit failure as a success.
        @traceable(name=self.name, run_type="chain")
        async def traced(prompt: str) -> dict:
            run_tree = get_current_run_tree()
            try:
                await stream()
            except Exception as e:
                _mark_failed(run_tree, _classify(e))  # traceable records the exception itself as the error
                raise

            error = self._outcome(final_state)
            if error:
                _mark_failed(run_tree, error)
                if run_tree:
                    run_tree.error = f"{error.kind}: {error.message}"  # red in LangSmith, like the RunResult
            elif run_tree:
                run_tree.add_tags(["succeeded"])
            answer = _last_claude_text(final_state.get("messages", [])) or ""
            output = final_state.get("output")
            return {
                "answer": vault.detokenise(answer) if vault else answer,
                "output": vault.detokenise(output) if vault else output,
                "token_map": vault.token_map() if vault else {},
            }

        token = current_trace.set(trace)  # log() calls during this run go to this trace
        try:
            # this workflow's LangSmith project; keeps any client already set (tracing_context would reset it to None)
            with tracing_context(project_name=project, client=get_tracing_context().get("client")):
                await traced(real_prompt, langsmith_extra={
                    "run_id": run_id, "project_name": project, "tags": [self.name], "metadata": metadata})
        except Exception as e:
            trace.fail(e)
            e.trace = trace  # so execute() can still report usage
            e.final_state = final_state  # and what Claude had said so far
            e.trace_file = str(trace.path)  # so the route can say where the trace is
            e.langsmith_run_id = trace.langsmith_run_id
            raise
        finally:
            current_trace.reset(token)

        error = self._outcome(final_state)  # so the trace's Result says failed when the RunResult will
        trace.finish(final_state, f"{error.kind}: {error.message}" if error else None)
        if vault and self.reveal_pii_in_answer:
            # after the trace is written, so only the caller of the API sees real values; Claude and the logs keep tokens
            answer = _last_claude_text(final_state.get("messages", []))
            final_state = {**final_state, "answer": vault.detokenise(answer) if answer else answer}
            if "output" in final_state:
                final_state["output"] = vault.detokenise(final_state["output"])
        return final_state, trace


def _last_claude_text(messages: list) -> str | None:
    """Claude's last non-empty text. A run stopped mid-loop ends on a tool result, which isn't an answer."""
    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and msg.text:
            return msg.text
    return None


def _mark_failed(run_tree, error: RunError) -> None:
    """Tag the LangSmith run with why it failed, so failed runs can be filtered by kind (failed:output, ...)."""
    if run_tree:
        run_tree.add_tags(["failed", f"failed:{error.kind}"])
        run_tree.add_metadata({"error_kind": error.kind})


class RunLimitExceeded(Exception):
    """The run went over its cost budget."""


def _classify(e: Exception) -> RunError:
    """Turn an exception from run() into a RunError with a kind and a readable message."""
    if isinstance(e, RunLimitExceeded):
        return RunError(kind="limit", message=str(e))
    if isinstance(e, GraphRecursionError):
        return RunError(kind="limit", message=f"Hit the recursion limit: {e}")
    if isinstance(e, anthropic.APIError):
        return RunError(kind="model", message=f"{type(e).__name__}: {e}")
    return RunError(kind="internal", message=f"{type(e).__name__}: {e}")
