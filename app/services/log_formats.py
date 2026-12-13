# Log formats as data (a regex with named groups plus a strptime format) that Python verifies before saving, so Claude can teach the log tools a new format without any of its code running.
import json
import re
import warnings
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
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

SERIOUS = {"WARN", "ERROR", "FATAL"}
# a level or a dropped line whose text says this is an error; such a level can't be mapped below WARN
ERROR_WORD = re.compile(r"\b(ERR(OR)?|FATAL|SEVERE|CRIT(ICAL)?|FAIL(URE|ED)?|PANIC|EMERG(ENCY)?|ALERT|EXCEPTION)\b", re.I)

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
    levels: dict[str, str] = field(default_factory=dict)  # this log's own level names -> known levels, e.g. {"FAILURE": "ERROR"}

    def __post_init__(self):
        object.__setattr__(self, "levels", {k.strip().upper(): v.strip().upper() for k, v in (self.levels or {}).items()})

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


def normalise_level(raw: str, levels: dict[str, str] | None = None) -> str:
    """'warning' -> 'WARN', 'notice' -> 'INFO', then the format's own mapping ('failure' -> 'ERROR' if it says so);
    unknown levels are returned upper-cased so the verifier can name them."""
    level = raw.strip().upper()
    if level in LEVEL_ALIASES:
        return LEVEL_ALIASES[level]
    return (levels or {}).get(level, level)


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
        "level": normalise_level(fields["level"], fmt.levels),
        "context": (fields.get("context") or "").strip(),
        "source": (fields.get("source") or "").strip(),
        "message": fields["message"].strip(),
    }


def group_pattern(pattern: str, name: str) -> str | None:
    """The regex inside (?P<name>...), e.g. the timestamp's, so it can be looked for on lines the whole pattern missed."""
    opening = f"(?P<{name}>"
    start = pattern.find(opening)
    if start == -1:
        return None
    depth, in_class, i = 1, False, start + len(opening)
    while i < len(pattern):
        c = pattern[i]
        if c == "\\":
            i += 2
            continue
        if in_class:
            in_class = c != "]"
        elif c == "[":
            in_class = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return pattern[start + len(opening):i]
        i += 1
    return None


def mapping_problems(levels: dict[str, str]) -> list[str]:
    """What's wrong with a format's own level mapping, before any line is read."""
    problems = []
    if bad := {k: v for k, v in levels.items() if v not in KNOWN_LEVELS}:
        problems.append(f"Levels must map to one of {sorted(KNOWN_LEVELS)}, not {bad}.")
    if known := sorted(k for k in levels if k in KNOWN_LEVELS or k in LEVEL_ALIASES):
        problems.append(f"{known} are already known levels; don't map them.")
    if downgraded := sorted(k for k, v in levels.items() if ERROR_WORD.search(k) and v not in SERIOUS):
        problems.append(f"{downgraded} read like errors, so they must map to WARN, ERROR or FATAL.")
    if empty := [k for k in levels if not k or len(k) > 20]:
        problems.append(f"Level names are 1-20 characters, not {empty}.")
    return problems


def verify_format(fmt: LogFormat, lines: Iterable[str]) -> dict:
    """Check a proposed format against real lines. Python decides, not Claude: ok is True only if every check passes.

    One pass over any iterable of lines (a file streams through without being held in memory), so a level or an
    error that first appears at line 180,000 is checked like one at line 2.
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
    problems += mapping_problems(fmt.levels)
    if problems:
        return {"ok": False, "problems": problems, "checked": 0}

    try:  # finds the timestamp on lines the whole pattern missed: such a line is a record, not a stack trace line
        timestamp_regex = re.compile(group_pattern(fmt.pattern, "timestamp") or "(?!)")
    except re.error:
        timestamp_regex = re.compile("(?!)")

    checked, unmatched_count, unmatched = 0, 0, []
    dropped_records, dropped_errors = 0, []  # unmatched lines that start with a valid timestamp / and read like errors
    levels, raw_levels, first_line = Counter(), Counter(), {}
    bad_times, first_bad_time = 0, None
    times, out_of_order, previous = 0, 0, None
    for number, line in enumerate(lines, start=1):
        line = line.rstrip("\r\n")
        if not line.strip():
            continue
        checked += 1
        record = parse(fmt, line)
        if record is None:
            unmatched_count += 1
            if len(unmatched) < 5:
                unmatched.append({"line_number": number, "line": line[:200]})
            if _starts_like_a_record(line, timestamp_regex, fmt.timestamp_format):
                dropped_records += 1
                if ERROR_WORD.search(line) and len(dropped_errors) < 5:
                    dropped_errors.append({"line_number": number, "line": line[:200]})
            continue
        raw = fmt.regex.fullmatch(line)["level"].strip().upper()
        raw_levels[raw] += 1
        first_line.setdefault(raw, number)
        levels[record["level"]] += 1
        try:
            time = parse_time(record["timestamp"], fmt.timestamp_format)
        except ValueError:
            bad_times += 1
            first_bad_time = first_bad_time or (number, record["timestamp"])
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
    if bad_levels := {raw: n for raw, n in raw_levels.items() if normalise_level(raw, fmt.levels) not in KNOWN_LEVELS}:
        named = ", ".join(f"{raw} ({n}, first at line {first_line[raw]})" for raw, n in Counter(bad_levels).most_common(8))
        problems.append(f"Levels that aren't log levels: {named}. If one really is this log's level, map it with "
                        f"levels, e.g. {{\"{next(iter(bad_levels))}\": \"ERROR\"}}; known: {sorted(KNOWN_LEVELS | set(LEVEL_ALIASES))}.")
    if raw_levels and not any(raw in KNOWN_LEVELS or raw in LEVEL_ALIASES for raw in raw_levels):
        problems.append("No line has a standard level (INFO, WARN, ERROR...), so the level group isn't a level column; "
                        "a mapping can only add a log's other level names to one. If the lines have no level, escalate.")
    if unused := sorted(set(fmt.levels) - set(raw_levels)):
        problems.append(f"The mapping names levels the file never uses: {unused}. Map only levels the file has.")
    if dropped_errors:
        example = dropped_errors[0]
        problems.append(f"{dropped_records} lines start with a valid timestamp but don't match, and some read like errors, "
                        f"e.g. line {example['line_number']}: {example['line']!r}. The investigator would skip them; "
                        "widen the pattern (often the level group) so they match.")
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
        "raw_levels": {raw: {"count": n, "first_line": first_line[raw]} for raw, n in raw_levels.most_common(20)},
        "unmatched_records": dropped_records,
        "unmatched_examples": dropped_errors or unmatched,
    }


def _starts_like_a_record(line: str, timestamp_regex: re.Pattern, timestamp_format: str) -> bool:
    """True when the start of the line holds a timestamp that parses, i.e. a log record the pattern failed on."""
    found = timestamp_regex.search(line[:120])
    if not found or not found.group().strip():
        return False
    try:
        parse_time(found.group(), timestamp_format)
        return True
    except ValueError:
        return False


def formats_dir() -> Path:
    return Path(settings.log_formats_dir)


def load_formats() -> dict[str, LogFormat]:
    """Built-in formats plus every saved one in LOG_FORMATS_DIR."""
    formats = dict(BUILTIN)
    if formats_dir().is_dir():
        for path in sorted(formats_dir().glob("*.json")):
            data = json.loads(path.read_text())
            formats[data["name"]] = LogFormat(data["name"], data["pattern"], data["timestamp_format"], data.get("levels", {}))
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
        "levels": fmt.levels,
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
