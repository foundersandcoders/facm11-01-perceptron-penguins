# Workflow dataclass bundling state, tools and prompt, so a new workflow is config, not new graph code.
from dataclasses import dataclass, field
from uuid import uuid4

from langsmith import get_tracing_context, traceable, tracing_context

from app.core.config import settings
from app.core.monitoring import langsmith_enabled, langsmith_project
from app.services.pii_vault import PiiVault, current_vault
from app.services.trace_logger import TraceLogger, current_trace

from .graph import build_agent


@dataclass
class Workflow:
    """One workflow: which state, which tools and which prompt to run the shared loop with."""

    name: str
    state_schema: type  # e.g. AgentState or ZimState, from app/schemas/graph.py
    tools: list  # the @tool functions this workflow may use, from app/core/langgraph/tools/
    prompt: str  # the default user message
    initial_state: dict = field(default_factory=dict)  # starting values for fields other than messages
    model_name: str | None = None  # None = settings.default_model
    recursion_limit: int | None = None  # None = settings.recursion_limit
    system_prompt: str | None = None  # sent as a system message on every run, even with a custom prompt
    tokenise_pii: bool = False  # opt-in: Claude, trace files and the answer see tokens; real values only go to LangSmith
    reveal_pii_in_answer: bool = False  # with tokenise_pii: the API answer gets real values back (Claude and logs don't)

    def build(self):
        """Compile this workflow's graph."""
        return build_agent(self.state_schema, self.tools, self.model_name, tokenise=self.tokenise_pii)

    async def run(self, prompt: str | None = None) -> tuple[dict, TraceLogger]:
        """Run the workflow to END, logging every step, and return the final state (tokenised answer, plus a real-value
        "answer" when reveal_pii_in_answer is on) and its trace.

        Traced to LangSmith as a parent run (id = langsmith_run_id) whose input is the real prompt and whose output is
        the real answer and the token map; the graph run under it, like everything else, only has tokens.
        """
        vault = PiiVault() if self.tokenise_pii else None
        vault_token = current_vault.set(vault)
        try:
            return await self._run(prompt or self.prompt, vault)
        finally:
            current_vault.reset(vault_token)  # the real values are dropped with the vault

    async def _run(self, real_prompt: str, vault: PiiVault | None) -> tuple[dict, TraceLogger]:
        agent = self.build()
        prompt = vault.tokenise(real_prompt) if vault else real_prompt
        messages = [("system", self.system_prompt)] if self.system_prompt else []
        state = {**self.initial_state, "messages": [*messages, ("user", prompt)]}
        limit = self.recursion_limit or settings.recursion_limit
        model = self.model_name or settings.default_model
        run_id = uuid4()  # same id in the trace file and LangSmith, so one finds the other
        project = langsmith_project(self.name)
        langsmith = (project, str(run_id)) if langsmith_enabled() else None
        trace = TraceLogger(self.name, prompt, model, self.initial_state, langsmith, self.system_prompt)

        # run_name/tags/metadata label the run in LangSmith; LangSmith ignores them when tracing is off
        metadata = {"workflow": self.name, "model": model, "trace_file": str(trace.path)}
        config = {
            "recursion_limit": limit,
            "run_name": f"{self.name} graph",
            "tags": [self.name],
            "metadata": metadata,
        }

        final_state = state

        # The parent LangSmith run: real prompt in, real answer and token map out. A no-op when tracing is off.
        @traceable(name=self.name, run_type="chain")
        async def traced(prompt: str) -> dict:
            nonlocal final_state
            # "updates" = what each node returned (for the trace); "values" = the full state after it
            async for mode, chunk in agent.astream(state, config=config, stream_mode=["updates", "values"]):
                if mode == "updates":
                    for node, update in chunk.items():
                        trace.log_update(node, update)
                else:
                    final_state = chunk
            answer = final_state["messages"][-1].text if final_state.get("messages") else ""
            return {"answer": vault.detokenise(answer) if vault else answer,
                    "token_map": vault.token_map() if vault else {}}

        token = current_trace.set(trace)  # log() calls during this run go to this trace
        try:
            # this workflow's LangSmith project; keeps any client already set (tracing_context would reset it to None)
            with tracing_context(project_name=project, client=get_tracing_context().get("client")):
                await traced(real_prompt, langsmith_extra={
                    "run_id": run_id, "project_name": project, "tags": [self.name], "metadata": metadata})
        except Exception as e:
            trace.fail(e)
            e.trace_file = str(trace.path)  # so the route can say where the trace is
            e.langsmith_run_id = trace.langsmith_run_id
            raise
        finally:
            current_trace.reset(token)

        trace.finish(final_state)
        if vault and self.reveal_pii_in_answer and final_state.get("messages"):
            # after the trace is written, so only the caller of the API sees real values
            final_state = {**final_state, "answer": vault.detokenise(final_state["messages"][-1].text)}
        return final_state, trace
