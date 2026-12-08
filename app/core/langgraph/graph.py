# Builds the model -> tools -> model LangGraph loop for any state and tools, so workflows don't rewrite it.
# With tokenise=True every tool is wrapped so Claude only sees PII tokens; real values are only traced to LangSmith (app/services/pii_vault.py).
# Every tool result over the run's limit is stored and Claude gets a receipt plus search/read tools (app/services/result_store.py).
# With checks, Claude's final answer is checked; a failed check goes back to Claude once (app/services/checks.py).
import asyncio
import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest
from langsmith import traceable

from app.services.llm import make_model, make_structured_model
from app.services.pii_vault import current_vault
from app.services.result_store import current_store
from app.services.trace_logger import current_trace, log

from .tools import RESULT_TOOLS

RESPOND_PROMPT = (
    "Below is the transcript of an agent's investigation. Return its result in the required structured format. "
    "Use only facts from the transcript; don't invent values.\n\n<transcript>\n{transcript}\n</transcript>"
)
RESPOND_ATTEMPTS = 2  # one retry, with the validation error fed back
CHECK_RETRIES = 1  # times a failed check goes back to Claude before the run fails
CHECK_FEEDBACK = "check"  # name on the harness's feedback messages, so they don't count as evidence or as the prompt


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


async def _cap_result(request: ToolCallRequest, execute):
    """Hook on every tool call: a text result over the run's limit is stored, and Claude gets a receipt instead.
    Runs after _tokenising, so the store only ever holds tokens. Leaves Command results and content blocks alone."""
    result = await execute(request)
    store = current_store.get()  # None when the workflow has no limit, or a test calls the graph directly
    if store is None or not isinstance(result, ToolMessage) or not isinstance(result.content, str):
        return result
    if len(result.content) <= store.limit:  # search_result and read_result always are
        return result
    name = request.tool_call["name"]
    result_id = await asyncio.to_thread(store.add, name, result.content)  # splitting tens of MB: off the event loop
    receipt = store.receipt(result_id)
    log(f"{name} returned {len(result.content):,} characters, over the {store.limit:,} limit: stored as {result_id}; "
        f"Claude gets a {len(receipt):,}-character receipt")
    return result.model_copy(update={"content": receipt})  # same tool_call_id, name and status


def build_agent(
    state_schema: type,
    tools: list,
    model_name: str | None = None,
    output_schema: type | None = None,
    tokenise: bool = True,
    result_tools: bool = False,
    checks: list | None = None,
):
    """Build the model -> tools -> model loop for any state schema and tool list.

    With an output_schema, the loop ends in a respond node that turns the conversation into a validated result.
    tokenise=True wraps every tool in _tokenising, so any tool, including future ones, is covered without code of its own.
    Tool results over the run's limit are stored (Workflow.run opens the store); result_tools=True adds search_result and
    read_result to reach them. They come after _tokenising: they search the stored, tokenised text with the tokens Claude sends.
    With checks, a check node runs them on Claude's final answer (see make_check).
    """
    if tokenise:
        tools = [_tokenising(t) for t in tools]
    if result_tools:
        tools = [*tools, *RESULT_TOOLS]
    model = make_model(tools, model_name)  # bound to this workflow's tools only

    async def call_model(state: dict) -> dict:  # reads the current state, returns a state update
        """Ask Claude for the next response."""
        return {"messages": [await model.ainvoke(state["messages"])]}

    builder = StateGraph(state_schema)  # every node shares this state shape

    builder.add_node("call_model", call_model)
    builder.add_node("run_tools", ToolNode(tools, awrap_tool_call=_cap_result))  # runs whichever tool Claude asked for

    finish = "respond" if output_schema else END  # typed workflows end in respond, others just stop
    builder.add_edge(START, "call_model")
    builder.add_conditional_edges(
        "call_model",
        should_continue,
        {"run_tools": "run_tools", END: "check" if checks else finish, "cut_off": END},
    )
    builder.add_edge("run_tools", "call_model")

    if checks:
        builder.add_node("check", make_check(checks))
        builder.add_conditional_edges("check", lambda state: after_check(state, checks),
                                      {"call_model": "call_model", "failed": END, "passed": finish})

    if output_schema:
        builder.add_node("respond", make_respond(output_schema, model_name))
        builder.add_edge("respond", END)

    return builder.compile()


def answer_problems(messages: list, checks: list) -> list[str]:
    """What the checks say about Claude's last answer. Evidence: the prompt and every tool result (not our feedback)."""
    prompt = next((m.text for m in messages if isinstance(m, HumanMessage) and m.name != CHECK_FEEDBACK), "")
    evidence = [prompt, *(m.text for m in messages if isinstance(m, ToolMessage))]
    return [problem for check in checks for problem in check(messages[-1].text, evidence)]


def make_check(checks: list):
    """A node that runs the checks on Claude's final answer. A failure goes back to Claude, asking for the whole answer
    again (CHECK_RETRIES times); after that the run fails with error.kind "check" (Workflow._outcome)."""

    async def check(state: dict) -> dict:
        problems = answer_problems(state["messages"], checks)
        if not problems:
            log("answer checks passed")
            return {}
        log(f"answer checks failed: {'; '.join(problems)}", "warning")
        if _feedback_sent(state) >= CHECK_RETRIES:
            return {}
        feedback = (
            "Your answer failed these checks:\n" + "\n".join(f"- {p}" for p in problems) + "\n\n"
            "Use your tools to find the evidence, or drop the claim. Then write your complete answer again."
        )
        return {"messages": [HumanMessage(feedback, name=CHECK_FEEDBACK)]}

    return check


def after_check(state: dict, checks: list) -> str:
    """Back to Claude if the check node sent feedback; otherwise on to respond/END, or END if the checks still fail."""
    if isinstance(state["messages"][-1], HumanMessage):
        return "call_model"
    return "failed" if answer_problems(state["messages"], checks) else "passed"


def _feedback_sent(state: dict) -> int:
    return sum(isinstance(m, HumanMessage) and m.name == CHECK_FEEDBACK for m in state["messages"])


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
    """The conversation as plain text: who said what, which tools were called with what, and what they returned.

    An answer that failed its checks and the feedback on it are left out, so only the corrected answer is read.
    """
    feedback = {i for i, msg in enumerate(messages) if isinstance(msg, HumanMessage) and msg.name == CHECK_FEEDBACK}
    rejected = feedback | {i - 1 for i in feedback}
    lines = []
    for i, msg in enumerate(messages):
        if isinstance(msg, SystemMessage) or i in rejected:
            continue  # standing rules (can be thousands of tokens), or an answer the checks sent back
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
        trace.add_usage(raw.usage_metadata)
