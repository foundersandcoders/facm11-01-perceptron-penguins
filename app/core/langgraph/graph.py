# Builds the model -> tools -> model LangGraph loop for any state and tools, so workflows don't rewrite it.
# Every tool is wrapped so Claude only sees PII tokens; the real values are only traced to LangSmith (app/services/pii_vault.py).
import asyncio

from langchain_core.tools import BaseTool, StructuredTool
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langsmith import traceable

from app.services.llm import make_model
from app.services.pii_vault import current_vault


def should_continue(state: dict) -> str:  # reads the state to pick the next node
    """Run tools if Claude asked for any, otherwise finish."""
    last_message = state["messages"][-1]

    if last_message.tool_calls:
        return "run_tools"

    return END


def _tokenising(tool: BaseTool) -> BaseTool:
    """The same tool (name, description, args) for Claude, but it swaps tokens in its args for the real values, runs the
    real tool in a LangSmith step that records the real input and output, and returns its output tokenised."""

    @traceable(name=f"{tool.name} (real values)", run_type="tool")
    async def real_call(args: dict):
        if isinstance(tool, StructuredTool) and tool.coroutine:
            return await tool.coroutine(**args)
        if isinstance(tool, StructuredTool) and tool.func:
            return await asyncio.to_thread(tool.func, **args)  # to_thread copies the context (vault, trace)
        return await tool.ainvoke(args)

    async def run(**args):
        vault = current_vault.get()
        if vault is None:  # no run open (e.g. a test calling the graph directly): nothing to swap
            return await real_call(args)
        try:
            result = await real_call(vault.detokenise(args))
        except Exception as e:  # tools shouldn't raise, but an exception's text could carry PII
            result = f"Error: {type(e).__name__}: {e}"
        return vault.tokenise(result)

    return StructuredTool.from_function(
        coroutine=run, name=tool.name, description=tool.description, args_schema=tool.args_schema, infer_schema=False,
    )


def build_agent(state_schema: type, tools: list, model_name: str | None = None, tokenise: bool = True):
    """Build the model -> tools -> model loop for any state schema and tool list. tokenise=True wraps every tool in
    _tokenising, so any tool, including future ones, is covered without code of its own."""
    if tokenise:
        tools = [_tokenising(t) for t in tools]
    model = make_model(tools, model_name)  # bound to this workflow's tools only

    async def call_model(state: dict) -> dict:  # reads the current state, returns a state update
        """Ask Claude for the next response."""
        return {"messages": [await model.ainvoke(state["messages"])]}

    builder = StateGraph(state_schema)  # every node shares this state shape

    builder.add_node("call_model", call_model)
    builder.add_node("run_tools", ToolNode(tools))  # runs whichever tool Claude asked for

    builder.add_edge(START, "call_model")
    builder.add_conditional_edges(
        "call_model",
        should_continue,
        {
            "run_tools": "run_tools",
            END: END,
        },
    )
    builder.add_edge("run_tools", "call_model")

    return builder.compile()
