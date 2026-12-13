# Log formats as data (a regex with named groups plus a strptime format) that Python verifies before saving, so Claude can teach the log tools a new format without any of its code running.
import json
import re
import warnings
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from itertools import islice
from pathlib import Path

from app.core.config import settings

REQUIRED_GROUPS = {"timestamp", "level", "message"}
OPTIONAL_GROUPS = {"source", "context"}
KNOWN_LEVELS = {"TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"}
# other spellings of those levels, e.g. Apache's [notice] or syslog's crit
LEVEL_ALIASES = {
    "NOTICE": "INFO",
    "WARNING": "WARN",
    "ERR": "ERROR",
    "SEVERE": "ERROR",
    "CRITICAL": "FATAL",
    "CRIT": "FATAL",
    "ALERT": "FATAL",
    "EMERG": "FATAL",
    # Android logcat's one-letter levels
    "V": "TRACE",
    "D": "DEBUG",
    "I": "INFO",
    "W": "WARN",
    "E": "ERROR",
    "F": "FATAL",
}

MIN_MATCH_RATE = 0.9  # lines that don't match are skipped by the log tools, e.g. stack traces
MAX_OUT_OF_ORDER = 0.02  # busy multi-threaded logs can be slightly out of order
DETECT_LINES = 50  # how many lines detect_format reads to pick a format
DETECT_MIN_RATE = 0.5  # lower than MIN_MATCH_RATE: the first lines of a log can hold a long stack trace
NAME = re.compile(r"^[a-z0-9_]{1,40}$")  # also the file name, so no paths


@dataclass(frozen=True)
class LogFormat:
    """One log format: a regex whose named groups give the fields, and how to read its timestamps."""

    name: str
    pattern: str  # named groups: timestamp, level, message (required); source, context (optional)
    timestamp_format: str  # for datetime.strptime, e.g. "%Y-%m-%d %H:%M:%S,%f"

    @cached_property
    def regex(self) -> re.Pattern:
        return re.compile(self.pattern)


# The one format the investigator knew before formats could be learned; can't be overwritten.
HADOOP = LogFormat(
    name="hadoop",
    pattern=(
        r"(?P<timestamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) (?P<level>[A-Z]+) "
        r"\[(?P<context>[^\]]*)\] (?P<source>[^:\s]+): ?(?P<message>.*)"
    ),
    timestamp_format="%Y-%m-%d %H:%M:%S,%f",
)
BUILTIN = {HADOOP.name: HADOOP}


def normalise_level(raw: str) -> str:
    """'warning' -> 'WARN', 'notice' -> 'INFO'; unknown levels are returned upper-cased so the verifier can name them."""
    level = raw.strip().upper()
    return LEVEL_ALIASES.get(level, level)


def parse_time(value: str, timestamp_format: str) -> datetime:
    """strptime without the warning Python 3.13 gives for formats with no year (e.g. syslog's 'Dec 10 06:55:46')."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return datetime.strptime(value.strip(), timestamp_format)


def parse(fmt: LogFormat, line: str) -> dict | None:
    """The fields of one line, or None if the whole line doesn't match."""
    match = fmt.regex.fullmatch(line)
    if not match:
        return None
    fields = match.groupdict()
    return {
        "timestamp": fields["timestamp"].strip(),
        "level": normalise_level(fields["level"]),
        "context": (fields.get("context") or "").strip(),
        "source": (fields.get("source") or "").strip(),
        "message": fields["message"].strip(),
    }


def verify_format(fmt: LogFormat, lines: Iterable[str]) -> dict:
    """Check a proposed format against real lines. Python decides, not Claude: ok is True only if every check passes.

    One pass over any iterable of lines (a file streams through without being held in memory).
    """
    problems = []
    try:
        groups = set(re.compile(fmt.pattern).groupindex)
    except re.error as e:
        return {"ok": False, "problems": [f"The pattern isn't a valid regex: {e}"], "checked": 0}

    if missing := REQUIRED_GROUPS - groups:
        problems.append(f"Missing named groups: {sorted(missing)}. Required: {sorted(REQUIRED_GROUPS)}.")
    if unknown := groups - REQUIRED_GROUPS - OPTIONAL_GROUPS:
        problems.append(f"Unknown named groups: {sorted(unknown)}. Allowed: {sorted(REQUIRED_GROUPS | OPTIONAL_GROUPS)}.")
    if problems:
        return {"ok": False, "problems": problems, "checked": 0}

    checked, unmatched_count, unmatched = 0, 0, []
    levels, bad_levels, bad_times, first_bad_time = Counter(), Counter(), 0, None
    times, out_of_order, previous = 0, 0, None
    for line in lines:
        line = line.rstrip("\r\n")
        if not line.strip():
            continue
        checked += 1
        record = parse(fmt, line)
        if record is None:
            unmatched_count += 1
            if len(unmatched) < 5:
                unmatched.append({"line_number": checked, "line": line[:200]})
            continue
        levels[record["level"]] += 1
        if record["level"] not in KNOWN_LEVELS:
            bad_levels[record["level"]] += 1
        try:
            time = parse_time(record["timestamp"], fmt.timestamp_format)
        except ValueError:
            bad_times += 1
            first_bad_time = first_bad_time or (checked, record["timestamp"])
            continue
        times += 1
        out_of_order += previous is not None and time < previous
        previous = time

    if not checked:
        return {"ok": False, "problems": ["The file has no lines to check."], "checked": 0}

    matched = checked - unmatched_count
    match_rate = matched / checked
    if match_rate < MIN_MATCH_RATE:
        problems.append(f"Only {matched} of {checked} lines match ({match_rate:.0%}); at least {MIN_MATCH_RATE:.0%} must.")
    if bad_levels:
        problems.append(f"Levels that aren't log levels: {dict(bad_levels.most_common(5))}. "
                        f"Known: {sorted(KNOWN_LEVELS | set(LEVEL_ALIASES))}.")
    if bad_times:
        problems.append(f"{bad_times} timestamps don't parse with {fmt.timestamp_format!r}, "
                        f"e.g. {first_bad_time[1]!r} (line {first_bad_time[0]}).")
    if times and out_of_order > MAX_OUT_OF_ORDER * times:
        problems.append(f"{out_of_order} timestamps go backwards; the timestamp group or format is probably wrong.")

    return {
        "ok": not problems,
        "problems": problems,
        "checked": checked,
        "matched": matched,
        "match_rate": round(match_rate, 3),
        "levels": dict(levels),
        "unmatched_examples": unmatched,
    }


def formats_dir() -> Path:
    return Path(settings.log_formats_dir)


def load_formats() -> dict[str, LogFormat]:
    """Built-in formats plus every saved one in LOG_FORMATS_DIR."""
    formats = dict(BUILTIN)
    if formats_dir().is_dir():
        for path in sorted(formats_dir().glob("*.json")):
            data = json.loads(path.read_text())
            formats[data["name"]] = LogFormat(data["name"], data["pattern"], data["timestamp_format"])
    return formats


def save_format(fmt: LogFormat, report: dict, learned_from: str) -> Path:
    """Write a verified format to LOG_FORMATS_DIR/<name>.json, with the numbers that verified it."""
    if not NAME.fullmatch(fmt.name):
        raise ValueError(f"Format names are 1-40 lowercase letters, digits or _, not {fmt.name!r}")
    if fmt.name in BUILTIN:
        raise ValueError(f"{fmt.name!r} is a built-in format; pick another name")
    formats_dir().mkdir(parents=True, exist_ok=True)
    path = formats_dir() / f"{fmt.name}.json"
    data = {
        "name": fmt.name,
        "pattern": fmt.pattern,
        "timestamp_format": fmt.timestamp_format,
        "learned_from": learned_from,
        "verified": {k: report[k] for k in ("checked", "matched", "match_rate", "levels")},
    }
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path


def detect_format(lines: Iterable[str]) -> LogFormat | None:
    """The known format matching most of the first DETECT_LINES non-empty lines, if one matches at least DETECT_MIN_RATE of them.
    Reads only those lines, so a file iterator is never read to the end."""
    sample = list(islice((line.rstrip("\r\n") for line in lines if line.strip()), DETECT_LINES))
    if not sample:
        return None
    scored = [(sum(fmt.regex.fullmatch(line) is not None for line in sample) / len(sample), fmt)
              for fmt in load_formats().values()]
    rate, best = max(scored, key=lambda pair: pair[0])
    return best if rate >= DETECT_MIN_RATE else None
