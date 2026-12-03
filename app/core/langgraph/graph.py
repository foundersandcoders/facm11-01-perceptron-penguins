# Builds the model -> tools -> model LangGraph loop for any state and tools, so workflows don't rewrite it.
# With tokenise=True every tool is wrapped so Claude only sees PII tokens; real values are only traced to LangSmith (app/services/pii_vault.py).
import asyncio
import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langsmith import traceable

from app.services.llm import make_model, make_structured_model
from app.services.pii_vault import current_vault
from app.services.trace_logger import current_trace

RESPOND_PROMPT = (
    "Below is the transcript of an agent's investigation. Return its result in the required structured format. "
    "Use only facts from the transcript; don't invent values.\n\n<transcript>\n{transcript}\n</transcript>"
)
RESPOND_ATTEMPTS = 2  # one retry, with the validation error fed back


def should_continue(state: dict) -> str:  # reads the state to pick the next node
    """Run tools if Claude asked for any, stop if its answer was cut off, otherwise finish."""
    last_message = state["messages"][-1]

    if last_message.tool_calls:
        return "run_tools"
    if last_message.response_metadata.get("stop_reason") == "max_tokens":
        return "cut_off"  # don't spend a respond call on half an answer; execute() reports it as a limit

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


def build_agent(
    state_schema: type,
    tools: list,
    model_name: str | None = None,
    output_schema: type | None = None,
    tokenise: bool = True,
):
    """Build the model -> tools -> model loop for any state schema and tool list.

    With an output_schema, the loop ends in a respond node that turns the conversation into a validated result.
    tokenise=True wraps every tool in _tokenising, so any tool, including future ones, is covered without code of its own.
    """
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
            END: "respond" if output_schema else END,  # typed workflows end in respond, others just stop
            "cut_off": END,
        },
    )
    builder.add_edge("run_tools", "call_model")

    if output_schema:
        builder.add_node("respond", make_respond(output_schema, model_name))
        builder.add_edge("respond", END)

    return builder.compile()


def make_respond(output_schema: type, model_name: str | None = None):
    """A node that asks a tool-less Claude for an output_schema instance, retrying once with the error.

    It sends the conversation as one plain-text transcript: the API refuses tool_use/tool_result blocks when no
    tools are defined. Its reply isn't added to messages, so the last message stays Claude's prose answer.
    """
    structured = make_structured_model(output_schema, model_name)

    async def respond(state: dict) -> dict:
        """Turn the finished conversation into state["output"], or say why it couldn't in state["output_error"]."""
        messages = [HumanMessage(RESPOND_PROMPT.format(transcript=transcript(state["messages"])))]
        error = "no attempt made"

        for _ in range(RESPOND_ATTEMPTS):
            reply = await structured.ainvoke(messages)
            _count_tokens(reply.get("raw"))
            parsed, parsing_error = reply.get("parsed"), reply.get("parsing_error")

            if parsed is not None and parsing_error is None:
                return {"output": parsed.model_dump(mode="json"), "output_error": None}

            error = str(parsing_error or "Claude returned no structured result")
            raw = reply.get("raw")
            tried = [raw] if isinstance(raw, AIMessage) and raw.text else []  # its JSON, so Claude can fix it
            messages = [*messages, *tried, HumanMessage(f"That result was invalid: {error}\nReturn it again, fixed.")]

        return {"output": None, "output_error": error}

    return respond


def transcript(messages: list) -> str:
    """The conversation as plain text: who said what, which tools were called with what, and what they returned."""
    lines = []
    for msg in messages:
        if isinstance(msg, SystemMessage):
            continue  # the workflow's standing rules, not part of what happened; can be thousands of tokens
        if isinstance(msg, AIMessage):
            if msg.text:
                lines.append(f"[assistant] {msg.text}")
            for call in msg.tool_calls:
                lines.append(f"[tool call] {call['name']}({json.dumps(call['args'], default=str)})")
        elif isinstance(msg, ToolMessage):
            lines.append(f"[tool result: {msg.name}] {msg.text}")
        else:
            lines.append(f"[{msg.type}] {msg.text}")
    return "\n\n".join(lines)


def _count_tokens(raw) -> None:
    """Add respond's tokens to the run's trace; they aren't in messages, so the trace wouldn't see them."""
    trace = current_trace.get()
    if trace and isinstance(raw, AIMessage) and raw.usage_metadata:
        trace.input_tokens += raw.usage_metadata.get("input_tokens", 0)
        trace.output_tokens += raw.usage_metadata.get("output_tokens", 0)
