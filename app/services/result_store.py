# Per-run store for tool results too big for Claude's context: the full text stays here, split into numbered chunks, and
# Claude gets a short receipt plus two tools (search_result, read_result) to fetch only the parts it needs. Deterministic:
# no model summaries, no embeddings. In memory and dropped when the run ends, like the PII vault.
import re
from bisect import bisect_right
from contextvars import ContextVar
from dataclasses import dataclass

NUMBER = 9  # characters the "1234567  " line-number prefix adds to each line shown
PREVIEW_LINE = 200  # receipt lines and search snippets are cut to this many characters
MAX_MATCHES = 20


@dataclass
class StoredResult:
    tool: str
    text: str  # kept once; chunks are offsets into it
    lines: int
    starts: list[int]  # where each chunk starts in text
    first_lines: list[int]  # the line number each chunk starts on (a giant line can span chunks)


class ResultStore:
    """One run's oversized tool results. limit = the most characters a tool result may put in the context; everything
    this store hands back (receipt, a chunk, search matches) stays under it."""

    def __init__(self, limit: int):
        self.limit = limit
        self.chunk_chars = max(2 * NUMBER, limit // 2)  # a chunk with its line numbers and header fits under the limit
        self.results: dict[str, StoredResult] = {}

    def add(self, tool: str, text: str) -> str:
        """Store text, split into chunks at line breaks (a line longer than a chunk is split too); returns r1, r2, ..."""
        starts, first_lines, start, line = [], [], 0, 1
        while start < len(text):
            end = min(start + self.chunk_chars, len(text))
            while (end - start) + NUMBER * (text.count("\n", start, end) + 1) > self.chunk_chars:
                end = start + max(1, (end - start) // 2)  # many short lines: their numbers take the room
            if end < len(text) and (newline := text.rfind("\n", start, end)) >= 0:
                end = newline + 1  # end on a line break when the chunk holds one
            starts.append(start)
            first_lines.append(line)
            line += text.count("\n", start, end)
            start = end
        result_id = f"r{len(self.results) + 1}"
        self.results[result_id] = StoredResult(tool, text, text.rstrip("\n").count("\n") + 1, starts, first_lines)
        return result_id

    def receipt(self, result_id: str) -> str:
        """What Claude sees instead of the result: its size, how to reach it, and its first and last lines."""
        r = self.results[result_id]
        budget = self.limit // 8  # per end; a stored result is over the limit, so the two ends never overlap
        body = r.text.rstrip("\n")
        head = _fit(_numbered(body[:budget].split("\n"), 1), budget)
        parts = body[-budget:].split("\n")
        tail_lines = parts[1:] or parts  # the first part is cut mid-line, unless it's all there is
        tail = _fit(_numbered(tail_lines, r.lines - len(tail_lines) + 1)[::-1], budget)[::-1]
        return (
            f"[Result {result_id} from {r.tool} is too big for the context: {len(r.text):,} characters, "
            f"{r.lines:,} lines, stored in {len(r.starts):,} chunks. Find lines with search_result(result_id=\"{result_id}\", "
            f"text=...) or read one chunk with read_result(result_id=\"{result_id}\", chunk=N), N from 1 to {len(r.starts)}.]\n"
            "First lines:\n" + "\n".join(head) + "\n...\nLast lines:\n" + "\n".join(tail)
        )

    def read(self, result_id: str, chunk: int) -> str:
        """One chunk with line numbers."""
        r = self._get(result_id)
        if not 1 <= chunk <= len(r.starts):
            raise ValueError(f"{result_id} has chunks 1 to {len(r.starts)}, not {chunk}")
        end = r.starts[chunk] if chunk < len(r.starts) else len(r.text)
        lines = r.text[r.starts[chunk - 1]:end].removesuffix("\n").split("\n")
        first = r.first_lines[chunk - 1]
        header = f"[{result_id} chunk {chunk} of {len(r.starts)}, lines {first:,} to {first + len(lines) - 1:,} of {r.lines:,}]"
        return header + "\n" + "\n".join(f"{first + i:>7}  {line}" for i, line in enumerate(lines))

    def search(self, result_id: str, text: str) -> str:
        """Lines containing text (case-insensitive): how many, and the first matches with line and chunk numbers."""
        r = self._get(result_id)
        if not text:
            raise ValueError("text to search for is empty")
        matches, count, line, counted_to, line_end = [], 0, 1, 0, -1
        for hit in re.finditer(re.escape(text), r.text, re.IGNORECASE):
            if hit.start() < line_end:
                continue  # another hit on a line already counted
            line += r.text.count("\n", counted_to, hit.start())
            counted_to = hit.start()
            line_start = r.text.rfind("\n", 0, hit.start()) + 1
            line_end = r.text.find("\n", hit.start())
            if line_end < 0:  # the last line
                line_end = len(r.text)
            count += 1
            if len(matches) < MAX_MATCHES:
                snippet = r.text[max(line_start, hit.start() - PREVIEW_LINE // 2):line_end][:PREVIEW_LINE]
                matches.append(f"line {line:,} (chunk {bisect_right(r.starts, hit.start())}): {snippet}")
        found = f"1 line in {result_id} contains" if count == 1 else f"{count:,} lines in {result_id} contain"
        matches = _fit(matches, self.limit - len(found) - len(text) - 40)  # room for the header
        shown = f", first {len(matches)}" if count > len(matches) else ""
        return "\n".join([f"[{found} {text!r}{shown}]", *matches])

    def _get(self, result_id: str) -> StoredResult:
        if result_id not in self.results:
            raise KeyError(f"no result {result_id!r} in this run; ids so far: {', '.join(self.results) or 'none'}")
        return self.results[result_id]


def _numbered(lines: list[str], first: int) -> list[str]:
    """Lines with their numbers, each cut to PREVIEW_LINE."""
    return [f"{first + i:>7}  {line[:PREVIEW_LINE]}" for i, line in enumerate(lines)]


def _fit(lines: list[str], budget: int) -> list[str]:
    """The first lines that fit in budget characters, counting a newline after each (always at least one)."""
    kept, used = [], 0
    for line in lines:
        if kept and used + len(line) + 1 > budget:
            break
        kept.append(line)
        used += len(line) + 1
    return kept


current_store: ContextVar[ResultStore | None] = ContextVar("current_store", default=None)
