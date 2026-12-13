# Deterministic log parsing, stats and search for the log tools, so Python measures and Claude only interprets; formats come from app/services/log_formats.py.
# Every read streams the file line by line, so a 50 MB log never sits in memory as a list.
import re
from collections import Counter
from collections.abc import Iterator
from itertools import islice
from pathlib import Path

from app.core.config import settings
from app.services.log_formats import DETECT_LINES, LogFormat, detect_format, load_formats, parse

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


NEWLINE = "\n"  # lines end at \n only, as editors count them; stray \r before it are stripped, so \r\r\n is still one line
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")  # no slashes, so an upload can only land directly in LOG_DIR


def max_upload_bytes() -> int:
    """MAX_UPLOAD_MB in bytes (1 MB = 1,000,000 bytes, as the page counts them)."""
    return settings.max_upload_mb * 1_000_000


MAX_NUL_SHARE = 0.01  # a few NUL bytes are a cut-off write (common in Android/syslog after a crash); more is a binary file


def archive_kind(content: str) -> str | None:
    """'tar', 'gzip' or 'zip' when the upload is an archive rather than a log (as the browser decoded it: bad bytes become U+FFFD)."""
    if content[257:262] == "ustar":
        return "tar"
    if content.startswith("\x1f\ufffd") or content.startswith("\x1f\x8b"):
        return "gzip"
    if content.startswith("PK\x03\x04"):
        return "zip"
    return None


def save_log(name: str, content: str) -> tuple[Path, int]:
    """Write an uploaded log into LOG_DIR; returns the path and how many stray NUL bytes were removed.
    Refuses unsafe names, archives, binary content, oversized files and overwrites."""
    if not SAFE_NAME.fullmatch(name):
        raise ValueError("File names are letters, digits, . _ or - (up to 80), starting with a letter or digit")
    if kind := archive_kind(content):
        raise ValueError(f"That's a {kind} archive, not a log: extract the .log file from it and upload that")
    nuls = content.count("\x00")
    if nuls > MAX_NUL_SHARE * len(content):
        raise ValueError(f"That looks like a binary file ({nuls:,} NUL bytes); only text logs can be investigated")
    content = content.replace("\x00", "")
    if len(content.encode("utf-8")) > max_upload_bytes():
        raise ValueError(f"Logs can be at most {settings.max_upload_mb} MB")

    log_dir = Path(settings.log_dir).resolve()
    path = (log_dir / name).resolve()
    if not path.is_relative_to(log_dir):
        raise ValueError(f"{name} is outside the log folder")
    if path.exists():
        raise FileExistsError(f"{name} already exists in {settings.log_dir}/; pick it from the list or rename the file")

    log_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="")  # as uploaded: on Windows the default turns \r\n into \r\r\n
    return path, nuls


def describe_log(path: Path) -> dict:
    """Name, size, line count and detected format (None when no known format matches) of one log.
    Detects from the first lines only and counts the rest as it streams, so listing big logs stays cheap."""
    with open(path, encoding="utf-8", errors="replace", newline=NEWLINE) as f:
        fmt = detect_format(islice(f, DETECT_LINES * 4))  # a few blank lines at the top don't starve detection
        f.seek(0)
        lines = sum(1 for line in f if line.strip())
    return {
        "file_name": path.name,
        "size_bytes": path.stat().st_size,
        "lines": lines,
        "format": fmt.name if fmt else None,
    }


def list_logs() -> list[str]:
    """Names of the log files in LOG_DIR, so Claude can see what there is to investigate."""
    log_dir = Path(settings.log_dir)
    if not log_dir.is_dir():
        return []
    return sorted(p.name for p in log_dir.iterdir() if p.is_file() and not p.name.startswith("."))


def iter_lines(path: Path) -> Iterator[str]:
    """Every line of the file, newlines stripped, one at a time; bad bytes are replaced rather than failing the read."""
    with open(path, encoding="utf-8", errors="replace", newline=NEWLINE) as f:
        for line in f:
            yield line.rstrip("\r\n")


def read_sample(path: Path, count: int = 20) -> list[dict]:
    """The first count non-empty lines with their line numbers, for Claude to work out a format from."""
    numbered = ((n, line) for n, line in enumerate(iter_lines(path), start=1) if line.strip())
    return [{"line_number": n, "line": line[:300]} for n, line in islice(numbered, count)]


COLUMNS = 10  # the first whitespace- or |-separated fields of a line; a level column is nearly always among them
FEW_VALUES = 30  # a column with at most this many different values (digits ignored) is a field like a level, not free text
TOKEN = re.compile(r"[^\s|]+")


def read_varied_sample(path: Path, count: int = 20) -> list[dict]:
    """A sample from the whole file, for formats whose unusual lines come late: the first 5 lines, then one example of
    every value in each column that has only a few values (a level column, say): fewest-valued columns first, rarest values first.

    One streaming pass, so an ERROR first seen at line 180,000 is shown as readily as one at line 2.
    """
    head, values, examples = [], {}, {}  # values: column -> Counter of its values, or None once it has too many
    for number, line in enumerate(iter_lines(path), start=1):
        if not line.strip():
            continue
        if len(head) < 5:
            head.append({"line_number": number, "line": line[:300]})
        for column, token in enumerate(TOKEN.findall(line)[:COLUMNS]):
            seen = values.setdefault(column, Counter())
            if seen is None:
                continue
            value = re.sub(r"\d+", "0", token)
            seen[value] += 1
            examples.setdefault((column, value), (number, line[:300]))
            if len(seen) > FEW_VALUES:
                values[column] = None  # free text or ids: not a field worth sampling

    # columns with the fewest values first (a level column has a handful), and within one, its rarest values first
    rare = sorted(((n, column, value) for column, seen in values.items() if seen and len(seen) > 1
                   for value, n in seen.items()), key=lambda item: (len(values[item[1]]), item[0], item[1]))
    shown = {h["line_number"] for h in head}
    sample = list(head)
    for n, column, value in rare:
        if len(sample) >= count:
            break
        number, line = examples[(column, value)]
        if number not in shown:
            shown.add(number)
            sample.append({"line_number": number, "line": line, "why": f"column {column + 1} is {value!r} on {n:,} lines"})
    return sorted(sample, key=lambda item: item["line_number"])


def log_format(path: Path) -> LogFormat:
    """The file's format, detected from its first lines; ValueError when no known format matches."""
    fmt = detect_format(iter_lines(path))
    if fmt is None:
        raise ValueError(
            f"Unknown log format: none of {sorted(load_formats())} matches {path.name}. "
            "Run the tino_log_format workflow on it to learn its format first"
        )
    return fmt


def iter_records(path: Path, fmt: LogFormat) -> Iterator[dict | None]:
    """Each non-empty line parsed (with its line number), or None for a line that doesn't parse (e.g. a stack trace line)."""
    for number, line in enumerate(iter_lines(path), start=1):
        if not line.strip():
            continue
        record = parse(fmt, line)
        if record is not None:
            record["line_number"] = number
        yield record


def build_evidence(path: Path, top_n: int = 5) -> dict:
    """Level counts, first/last timestamps, and the most frequent WARN/ERROR/FATAL messages and sources.

    Every message gets an id (E1, E2...) and every source one (S1, S2...), so a report can cite exactly what it relies
    on and app/services/report_checks.py can check that the ids are real.

    One streaming pass: it keeps counters and the first line of each WARN/ERROR/FATAL message, never the whole file.
    """
    fmt = log_format(path)
    record_count, unparsed = 0, 0
    first_timestamp = last_timestamp = None
    levels, messages, sources = Counter(), Counter(), Counter()
    first_seen, last_seen = {}, {}  # message -> its first record / its latest timestamp

    for record in iter_records(path, fmt):
        if record is None:
            unparsed += 1
            continue
        record_count += 1
        first_timestamp = first_timestamp or record["timestamp"]
        last_timestamp = record["timestamp"]
        levels[record["level"]] += 1
        if record["level"] not in SERIOUS_LEVELS:
            continue
        message = record["message"]
        messages[message] += 1
        first_seen.setdefault(message, record)  # one example line per message, so every claim can point at a real line
        last_seen[message] = record["timestamp"]
        if record["source"]:
            sources[record["source"]] += 1

    message_evidence = [
        {"id": f"E{i}", "count": count, "first_seen": first_seen[message]["timestamp"],
         "last_seen": last_seen[message], **first_seen[message]}
        for i, (message, count) in enumerate(messages.most_common(top_n), start=1)
    ]
    return {
        "file": path.name,
        "format": fmt.name,
        "record_count": record_count,
        "unparsed_lines": unparsed,
        "first_timestamp": first_timestamp,
        "last_timestamp": last_timestamp,
        "level_stats": dict(levels),
        "top_sources": [{"id": f"S{i}", "source": s, "count": c}
                        for i, (s, c) in enumerate(sources.most_common(top_n), start=1)],
        "message_evidence": message_evidence,
    }


def search_log(path: Path, query: str, limit: int) -> tuple[int, list[dict]]:
    """How many lines contain query (case-insensitive), and the first limit of them with their line numbers.
    Only those are kept, so a query matching most of a big file still uses almost no memory."""
    query = query.lower()
    count, matches = 0, []
    for number, line in enumerate(iter_lines(path), start=1):
        if query in line.lower():
            count += 1
            if len(matches) < limit:
                matches.append({"line_number": number, "line": line})
    return count, matches
