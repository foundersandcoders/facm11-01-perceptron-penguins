# Deterministic log parsing, stats and search for the log tools, so Python measures and Claude only interprets; formats come from app/services/log_formats.py.
import re
from collections import Counter
from pathlib import Path

from app.core.config import settings
from app.services.log_formats import LogFormat, detect_format, load_formats, parse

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


MAX_UPLOAD_BYTES = 5_000_000  # a few MB of text is plenty for an investigation, and keeps a request from filling the disk
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")  # no slashes, so an upload can only land directly in LOG_DIR


def save_log(name: str, content: str) -> Path:
    """Write an uploaded log into LOG_DIR. Refuses unsafe names, binary content, oversized files and overwrites."""
    if not SAFE_NAME.fullmatch(name):
        raise ValueError("File names are letters, digits, . _ or - (up to 80), starting with a letter or digit")
    if "\x00" in content:
        raise ValueError("That looks like a binary file; only text logs can be investigated")
    if len(content.encode("utf-8")) > MAX_UPLOAD_BYTES:
        raise ValueError(f"Logs can be at most {MAX_UPLOAD_BYTES // 1_000_000} MB")

    log_dir = Path(settings.log_dir).resolve()
    path = (log_dir / name).resolve()
    if not path.is_relative_to(log_dir):
        raise ValueError(f"{name} is outside the log folder")
    if path.exists():
        raise FileExistsError(f"{name} already exists in {settings.log_dir}/; pick it from the list or rename the file")

    log_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def describe_log(path: Path) -> dict:
    """Name, size, line count and detected format (None when no known format matches) of one log."""
    lines = read_lines(path)
    fmt = detect_format(lines)
    return {
        "file_name": path.name,
        "size_bytes": path.stat().st_size,
        "lines": sum(1 for line in lines if line.strip()),
        "format": fmt.name if fmt else None,
    }


def list_logs() -> list[str]:
    """Names of the log files in LOG_DIR, so Claude can see what there is to investigate."""
    log_dir = Path(settings.log_dir)
    if not log_dir.is_dir():
        return []
    return sorted(p.name for p in log_dir.iterdir() if p.is_file() and not p.name.startswith("."))


def read_lines(path: Path) -> list[str]:
    """Every line of the file, newlines stripped; bad bytes are replaced rather than failing the read."""
    with open(path, encoding="utf-8", errors="replace") as f:
        return [line.rstrip("\r\n") for line in f]


def read_sample(path: Path, count: int = 20) -> list[dict]:
    """The first count non-empty lines with their line numbers, for Claude to work out a format from."""
    sample = []
    for number, line in enumerate(read_lines(path), start=1):
        if line.strip():
            sample.append({"line_number": number, "line": line[:300]})
        if len(sample) == count:
            break
    return sample


def load_log(path: Path) -> tuple[LogFormat, list[dict], int]:
    """The file's format, every line that parses (with its line number), and how many non-empty lines didn't."""
    lines = read_lines(path)
    fmt = detect_format(lines)
    if fmt is None:
        raise ValueError(
            f"Unknown log format: none of {sorted(load_formats())} matches {path.name}. "
            "Run the tino_log_format workflow on it to learn its format first"
        )

    records, unparsed = [], 0
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        record = parse(fmt, line)
        if record is None:
            unparsed += 1  # e.g. stack trace lines, which carry no level
            continue
        record["line_number"] = number
        records.append(record)
    return fmt, records, unparsed


def build_evidence(path: Path, top_n: int = 5) -> dict:
    """Level counts, first/last timestamps, and the most frequent WARN/ERROR/FATAL messages and sources.

    Every message gets an id (E1, E2...) and every source one (S1, S2...), so a report can cite exactly what it relies
    on and app/services/report_checks.py can check that the ids are real.
    """
    fmt, records, unparsed = load_log(path)
    serious = [r for r in records if r["level"] in SERIOUS_LEVELS]

    top_messages = Counter(r["message"] for r in serious).most_common(top_n)
    top_sources = Counter(r["source"] for r in serious if r["source"]).most_common(top_n)

    # one example line per top message, so every claim can point at a real line number
    message_evidence = []
    for i, (message, count) in enumerate(top_messages, start=1):
        matching = [r for r in serious if r["message"] == message]
        message_evidence.append({
            "id": f"E{i}",
            "count": count,
            "first_seen": matching[0]["timestamp"],
            "last_seen": matching[-1]["timestamp"],
            **matching[0],
        })

    return {
        "file": path.name,
        "format": fmt.name,
        "record_count": len(records),
        "unparsed_lines": unparsed,
        "first_timestamp": records[0]["timestamp"] if records else None,
        "last_timestamp": records[-1]["timestamp"] if records else None,
        "level_stats": dict(Counter(r["level"] for r in records)),
        "top_sources": [{"id": f"S{i}", "source": s, "count": c} for i, (s, c) in enumerate(top_sources, start=1)],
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
