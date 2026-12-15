# Writes one Markdown trace per run to tracelogs/<workflow>/workflow<datetime>.md, step by step, and echoes it to the terminal; PII tokenised.
import json
import logging
import time
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from app.core.config import settings
from app.services.pii_vault import tokenise_text
from app.services.pricing import cost_usd

logger = logging.getLogger("trawlers")  # terminal output, set up in app/core/logging.py

# The trace of the run happening right now. Set by Workflow.run(), read by log().
# A ContextVar keeps two runs at the same time from writing into each other's file.
current_trace: ContextVar["TraceLogger | None"] = ContextVar("current_trace", default=None)


def log(message: str, level: str = "info") -> None:
    """Log a line to the terminal and, during a run, to that run's trace file.

    Call it from anywhere: a workflow, a tool, a node. level = debug | info | warning | error.
    """
    message = tokenise_text(message)  # during a run, a tool's log line can't leak real values
    trace = current_trace.get()
    prefix = f"[{trace.workflow}] " if trace else ""
    getattr(logger, level, logger.info)(prefix + message)
    if trace:
        trace.note(message, level)


def tool_failed(msg: ToolMessage) -> bool:
    """The harness recognises both LangGraph errors and tools returning an Error: string."""
    return msg.status == "error" or msg.text.startswith("Error:") or msg.response_metadata.get("stored_error") is True


def _short(text: str, limit: int = 120) -> str:
    """First line of text, cut to limit, for one-line terminal summaries."""
    first = text.strip().splitlines()[0] if text.strip() else ""
    return first if len(first) <= limit else first[: limit - 1] + "…"


class TraceLogger:
    """Appends each graph step to a Markdown file as the run happens."""

    def __init__(
        self,
        workflow_name: str,
        prompt: str,
        model: str,
        initial_state: dict,
        langsmith: tuple[str, str] | None = None,  # (project, run id) when LangSmith tracing is on
        system_prompt: str | None = None,  # the workflow's system message, if it has one
    ):
        self.workflow = workflow_name
        self.model = model
        self.langsmith_run_id = langsmith[1] if langsmith else None
        folder = Path(settings.tracelog_dir) / workflow_name
        folder.mkdir(parents=True, exist_ok=True)

        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.path = folder / f"workflow{stamp}.md"
        n = 2
        while self.path.exists():  # two runs in the same second get _2, _3...
            self.path = folder / f"workflow{stamp}_{n}.md"
            n += 1

        self.started = time.monotonic()
        self.step = 0
        self.input_tokens = 0  # all input, cached tokens included
        self.output_tokens = 0
        self.cache_read_tokens = 0  # input served from the prompt cache (~5% of the input price)
        self.cache_write_tokens = 0  # input written to the prompt cache (1.25x the input price)
        self.tool_errors = 0  # tool results starting with "Error:", for RunResult.usage

        extra = {k: v for k, v in initial_state.items() if k != "messages"}
        self._write(
            f"# Run: {workflow_name}\n\n"
            f"| | |\n|---|---|\n"
            f"| Started | {datetime.now():%Y-%m-%d %H:%M:%S} |\n"
            f"| Model | `{model}` |\n"
            + (f"| Initial state | `{json.dumps(extra, default=str)}` |\n" if extra else "")
            + (f"| LangSmith | project `{langsmith[0]}`, run `{langsmith[1]}` |\n" if langsmith else "")
            + (f"\n## System prompt\n\n{system_prompt}\n" if system_prompt else "")
            + f"\n## Prompt\n\n{prompt}\n"
        )
        logger.info(f"[{self.workflow}] ▶ started · trace: {self.path}")
        logger.info(f"[{self.workflow}]   prompt: {_short(prompt)}")
        if langsmith:
            logger.info(f"[{self.workflow}]   langsmith: {langsmith[0]} · run {langsmith[1]}")

    def log_update(self, node: str, update: dict | None) -> None:
        """Log what one node returned (one graph step)."""
        self.step += 1
        lines = [f"\n## Step {self.step}: `{node}` (+{self._elapsed()})\n"]

        # a node whose tools return Command(update=...) in parallel streams a list of updates, one per tool
        for part in update if isinstance(update, list) else [update or {}]:
            for msg in part.get("messages", []):
                lines.append(self._message(msg))

            for key, value in part.items():  # custom state fields, e.g. ZimState's
                if key != "messages":
                    lines.append(f"**State `{key}`** ←\n\n```json\n{json.dumps(value, indent=2, default=str)}\n```\n")
                    logger.info(f"[{self.workflow}]   state {key} updated")

        self._write("\n".join(lines))

    def add_usage(self, usage: dict | None) -> None:
        """Count one Claude call's tokens (an AIMessage's usage_metadata) towards the run's totals and cost."""
        usage = usage or {}
        details = usage.get("input_token_details") or {}
        self.input_tokens += usage.get("input_tokens", 0)
        self.output_tokens += usage.get("output_tokens", 0)
        self.cache_read_tokens += details.get("cache_read") or 0
        self.cache_write_tokens += sum(
            details.get(k) or 0 for k in ("cache_creation", "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens")
        )

    @property
    def cost_usd(self) -> float | None:
        """What the run has cost so far, or None if the model has no price in app/services/pricing.py."""
        return cost_usd(self.model, self.input_tokens, self.output_tokens, self.cache_read_tokens, self.cache_write_tokens)

    def totals(self) -> str:
        """Tokens and cost so far, on one line."""
        cached = f" ({self.cache_read_tokens:,} from cache)" if self.cache_read_tokens else ""
        cost = f" · ${self.cost_usd:.4f}" if self.cost_usd is not None else ""
        return f"{self.input_tokens:,} in{cached} / {self.output_tokens:,} out tokens{cost}"

    def note(self, message: str, level: str = "info") -> None:
        """Add a log() line to the trace, in between steps."""
        self._write(f"\n> **{level.upper()}** (+{self._elapsed()}) {message}\n")

    def finish(self, final_state: dict, failure: str | None = None) -> None:
        """Log the final answer and totals. failure: why the run failed even though the graph finished."""
        answer = final_state["messages"][-1].text if final_state.get("messages") else ""
        flat = " ".join((failure or "").split()).replace("|", "\\|")  # one table cell: validation errors span lines
        status = f"❌ failed: {flat}" if failure else "✅ finished"
        self._write(
            f"\n## Result\n\n{answer}\n\n"
            f"| | |\n|---|---|\n"
            f"| Status | {status} |\n"
            f"| Duration | {self._elapsed()} |\n"
            f"| Steps | {self.step} |\n"
            f"| Tokens | {self.totals()} |\n"
        )
        (logger.error if failure else logger.info)(
            f"[{self.workflow}] {status} in {self._elapsed()} · {self.step} steps · "
            f"{self.totals()}"
        )

    def fail(self, error: Exception) -> None:
        """Log why the run stopped."""
        self._write(
            f"\n## Result\n\n"
            f"| | |\n|---|---|\n"
            f"| Status | ❌ failed |\n"
            f"| Error | `{type(error).__name__}: {error}` |\n"
            f"| Duration | {self._elapsed()} |\n"
            f"| Steps | {self.step} |\n"
            f"| Tokens | {self.totals()} |\n"
        )
        logger.error(tokenise_text(f"[{self.workflow}] ❌ failed after {self._elapsed()}: {type(error).__name__}: {error}"))

    def _message(self, msg: BaseMessage) -> str:
        """Markdown for one message, plus a one-line terminal summary."""
        tag = f"[{self.workflow}]   step {self.step}"

        if isinstance(msg, AIMessage):
            usage = msg.usage_metadata or {}
            self.add_usage(usage)

            parts = []
            if msg.text:
                parts.append(f"**Claude:**\n\n{msg.text}\n")
                logger.info(f"{tag} claude: {_short(msg.text)}")
            for call in msg.tool_calls:
                args = json.dumps(call["args"], indent=2, default=str)
                parts.append(f"**Tool call → `{call['name']}`**\n\n```json\n{args}\n```\n")
                logger.info(f"{tag} → {call['name']} {_short(json.dumps(call['args'], default=str), 100)}")
            if usage:
                cached = (usage.get("input_token_details") or {}).get("cache_read") or 0
                from_cache = f" ({cached:,} from cache)" if cached else ""
                parts.append(
                    f"_Tokens: {usage.get('input_tokens', 0):,} in{from_cache} / {usage.get('output_tokens', 0):,} out_\n"
                )
            return "\n".join(parts)

        if isinstance(msg, ToolMessage):
            failed = tool_failed(msg)
            self.tool_errors += failed
            status = " (error)" if failed else ""
            (logger.warning if failed else logger.info)(
                f"{tag} ← {msg.name}{status}: {_short(msg.text, 100)} ({len(msg.text):,} chars)"
            )
            return f"**Tool result ← `{msg.name}`{status}**\n\n```text\n{msg.text}\n```\n"

        logger.info(f"{tag} {msg.type}: {_short(msg.text)}")
        return f"**{msg.type}:**\n\n{msg.text}\n"

    def _elapsed(self) -> str:
        return f"{time.monotonic() - self.started:.1f}s"

    def _write(self, text: str) -> None:
        """Append to the trace file, tokenised: the file never holds real personal values (LangSmith has those)."""
        with self.path.open("a", encoding="utf-8") as f:
            f.write(tokenise_text(text))
