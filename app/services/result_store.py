# Per-run store for tool results too big for Claude's context: the full text stays here in numbered chunks, and Claude
# gets a short receipt plus two tools (search_result, read_result) to fetch only the parts it needs. Deterministic: no
# model summaries, no embeddings. In memory and dropped when the run ends, like the PII vault.
from contextvars import ContextVar
from dataclasses import dataclass

LINE_NUMBER = 9  # chars a "1234567  " line-number prefix adds, counted in every chunk's size
PREVIEW_LINE = 200  # receipt and search lines are cut to this many characters
MAX_MATCHES = 20


@dataclass
class StoredResult:
    tool: str
    chars: int
    lines: int
    chunks: list[list[tuple[int, str]]]  # each chunk: (line number, text) pieces; a line longer than a chunk is split


class ResultStore:
    """Holds one run's oversized tool results. limit = the most characters any one tool result may put in the context."""

    def __init__(self, limit: int):
        self.limit = limit
        self.chunk_chars = max(LINE_NUMBER + 1, limit // 2)  # a chunk plus its header always fits under the limit
        self.results: dict[str, StoredResult] = {}

    def add(self, tool: str, text: str) -> str:
        """Store text, split into chunks at line boundaries; returns its id (r1, r2, ...)."""
        result_id = f"r{len(self.results) + 1}"
        lines = text.splitlines()
        self.results[result_id] = StoredResult(tool, len(text), len(lines), self._split(lines))
        return result_id

    def _split(self, lines: list[str]) -> list[list[tuple[int, str]]]:
        room = self.chunk_chars - LINE_NUMBER  # text per piece, after its line number
        chunks, current, size = [], [], 0
        for number, line in enumerate(lines, 1):
            for start in range(0, max(len(line), 1), room):  # a giant line becomes several pieces with one number
                piece = line[start:start + room]
                if current and size + LINE_NUMBER + len(piece) + 1 > self.chunk_chars:
                    chunks.append(current)
                    current, size = [], 0
                current.append((number, piece))
                size += LINE_NUMBER + len(piece) + 1
        if current:
            chunks.append(current)
        return chunks

    def receipt(self, result_id: str) -> str:
        """What Claude sees instead of the result: its size, how to reach it, and its first and last lines."""
        r = self.results[result_id]
        budget = self.limit // 8  # each preview end; the whole receipt stays well under the limit
        head = _fit([p for chunk in r.chunks for p in chunk], budget)
        tail = _fit([p for chunk in reversed(r.chunks) for p in reversed(chunk)], budget)[::-1]
        if head and tail and tail[0][0] <= head[-1][0]:
            tail = [p for p in tail if p[0] > head[-1][0]]  # a short result: don't show the same lines twice
        return (
            f"[Result {result_id} from {r.tool} is too big for the context: {r.chars:,} characters, {r.lines:,} lines, "
            f"stored in {len(r.chunks):,} chunks. Find lines with search_result(result_id=\"{result_id}\", text=...) "
            f"or read one chunk with read_result(result_id=\"{result_id}\", chunk=N), N from 1 to {len(r.chunks)}.]\n"
            f"First lines:\n{_lines(head)}" + (f"\n...\nLast lines:\n{_lines(tail)}" if tail else "")
        )

    def read(self, result_id: str, chunk: int) -> str:
        """One chunk with line numbers; never more than the limit."""
        r = self._get(result_id)
        if not 1 <= chunk <= len(r.chunks):
            raise ValueError(f"{result_id} has chunks 1 to {len(r.chunks)}, not {chunk}")
        pieces = r.chunks[chunk - 1]
        header = f"[{result_id} chunk {chunk} of {len(r.chunks)}, lines {pieces[0][0]:,} to {pieces[-1][0]:,} of {r.lines:,}]"
        return header + "\n" + "\n".join(f"{n:>7}  {text}" for n, text in pieces)

    def search(self, result_id: str, text: str) -> str:
        """Lines containing text (case-insensitive): how many, and the first MAX_MATCHES with line and chunk numbers."""
        r = self._get(result_id)
        needle = text.lower()
        if not needle:
            raise ValueError("text to search for is empty")
        matches, count = [], 0
        for index, chunk in enumerate(r.chunks, 1):
            for number, piece in chunk:
                at = piece.lower().find(needle)
                if at < 0:
                    continue
                count += 1
                if len(matches) < MAX_MATCHES:
                    start = max(0, at - PREVIEW_LINE // 2)  # the part of a long line around the match
                    matches.append(f"line {number:,} (chunk {index}): {piece[start:start + PREVIEW_LINE]}")
        shown = f", first {len(matches)}" if count > len(matches) else ""
        lines = "1 line in {} contains" if count == 1 else f"{count:,} lines in {{}} contain"
        return f"[{lines.format(result_id)} {text!r}{shown}]\n" + "\n".join(matches)

    def _get(self, result_id: str) -> StoredResult:
        if result_id not in self.results:
            raise KeyError(f"no result {result_id!r} in this run; ids so far: {', '.join(self.results) or 'none'}")
        return self.results[result_id]


def _fit(pieces: list[tuple[int, str]], budget: int) -> list[tuple[int, str]]:
    """As many pieces as fit in budget characters, each cut to PREVIEW_LINE."""
    out, used = [], 0
    for number, text in pieces:
        text = text[:PREVIEW_LINE]
        if out and used + LINE_NUMBER + len(text) > budget:
            break
        out.append((number, text))
        used += LINE_NUMBER + len(text) + 1
    return out


def _lines(pieces: list[tuple[int, str]]) -> str:
    return "\n".join(f"{n:>7}  {text}" for n, text in pieces)


current_store: ContextVar[ResultStore | None] = ContextVar("current_store", default=None)
