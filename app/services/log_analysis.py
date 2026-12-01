# Deterministic log parsing, stats and search for the log tools, so Python measures and Claude only interprets.
from collections import Counter
from pathlib import Path

from app.core.config import settings

SERIOUS_LEVELS = {"WARN", "ERROR", "FATAL"}


def resolve_log_path(name: str) -> Path:
    """Turn a file name into a path inside LOG_DIR, refusing anything that points outside it."""
    log_dir = Path(settings.log_dir).resolve()
    path = (log_dir / name).resolve()

    if not path.is_relative_to(log_dir):
        raise ValueError(f"{name} is outside the log folder {settings.log_dir}/")
    if not path.is_file():
        raise FileNotFoundError(f"No log called {name} in {settings.log_dir}/")

    return path


def list_logs() -> list[str]:
    """Names of the log files in LOG_DIR, so Claude can see what there is to investigate."""
    log_dir = Path(settings.log_dir)
    if not log_dir.is_dir():
        return []
    return sorted(p.name for p in log_dir.iterdir() if p.is_file() and not p.name.startswith("."))


def parse_line(line: str) -> dict:
    """Split one Hadoop-style line: '<date> <time> <LEVEL> [<context>] <source>: <message>'."""
    date, time, level, remaining = line.split(maxsplit=3)

    context_end = remaining.find("]")
    if context_end == -1:
        raise ValueError("Invalid log format")

    context = remaining[: context_end + 1]
    source, message = remaining[context_end + 1 :].strip().split(":", maxsplit=1)

    return {
        "date": date,
        "time": time,
        "level": level,
        "context": context,
        "source": source,
        "message": message.strip(),
    }


def load_log(path: Path):
    """Yield every line that parses, with its line number; lines that don't parse are skipped."""
    with open(path, encoding="utf-8", errors="replace") as f:
        for number, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                record = parse_line(line)
            except (ValueError, IndexError):
                continue  # e.g. stack trace lines, which carry no level
            record["line_number"] = number
            yield record


def build_evidence(path: Path, top_n: int = 5) -> dict:
    """Level counts, first/last timestamps, and the most frequent WARN/ERROR/FATAL messages and sources."""
    records = list(load_log(path))
    serious = [r for r in records if r["level"] in SERIOUS_LEVELS]

    top_messages = Counter(r["message"] for r in serious).most_common(top_n)
    top_sources = Counter(r["source"] for r in serious).most_common(top_n)

    # one example line per top message, so every claim can point at a real line number
    message_evidence = []
    for message, count in top_messages:
        first = next(r for r in serious if r["message"] == message)
        message_evidence.append({"count": count, **first})

    return {
        "file": path.name,
        "record_count": len(records),
        "first_timestamp": f"{records[0]['date']} {records[0]['time']}" if records else None,
        "last_timestamp": f"{records[-1]['date']} {records[-1]['time']}" if records else None,
        "level_stats": dict(Counter(r["level"] for r in records)),
        "top_sources": [{"source": s, "count": c} for s, c in top_sources],
        "message_evidence": message_evidence,
    }


def search_log(path: Path, query: str) -> list[dict]:
    """Every line containing query (case-insensitive), with its line number."""
    query = query.lower()
    matches = []

    with open(path, encoding="utf-8", errors="replace") as f:
        for number, line in enumerate(f, start=1):
            if query in line.lower():
                matches.append({"line_number": number, "line": line.rstrip("\r\n")})

    return matches
