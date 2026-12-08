# Deterministic checks on a tino_log_investigator report against the tool results of the same run, so "no invented numbers" is measured, not just asked for.
import re

from langchain_core.messages import BaseMessage, ToolMessage

SECTIONS = ["Summary", "Observations", "Possible root causes", "Unknowns", "Recommended checks"]
NO_INCIDENT = "no incident found"  # the phrase the prompt asks for when the log shows nothing wrong
MIN_CHECKED_NUMBER = 10  # smaller numbers are mostly prose ("3 checks", "step 2"), so they aren't checked

EVIDENCE_ID = re.compile(r"\b[ES]\d+\b")
TOOL_EVIDENCE_ID = re.compile(r'"id": "([ES]\d+)"')
# 1,040 or 923 or 2015; a number inside a word (blk_123) is still a number
NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?!\d)|\d+")


def numbers(text: str) -> set[int]:
    return {int(n.replace(",", "")) for n in NUMBER.findall(text)}


def allowed_numbers(evidence: str) -> set[int]:
    """Every number in the tool results, read both ways: "09:03:50,123" is a timestamp (50 and 123), and "1,040" a count."""
    return numbers(evidence) | {int(n) for n in re.findall(r"\d+", evidence)}


def sections(answer: str) -> dict[str, str]:
    """The text under each '## ' heading, keyed by heading (without any '(…)' hint after it)."""
    found = {}
    for part in re.split(r"^##\s+", answer, flags=re.MULTILINE)[1:]:
        heading, _, body = part.partition("\n")
        found[heading.split("(")[0].strip().lower()] = body
    return found


def check_report(answer: str, tool_outputs: list[str]) -> list[str]:
    """Problems with a report; an empty list means it passed. tool_outputs are the texts every tool returned in the run."""
    problems = []
    evidence = "\n".join(tool_outputs)
    found = sections(answer)

    if missing := [s for s in SECTIONS if s.lower() not in found]:
        problems.append(f"Missing sections: {missing}")

    known_ids = set(TOOL_EVIDENCE_ID.findall(evidence))
    if unknown_ids := sorted(set(EVIDENCE_ID.findall(answer)) - known_ids):
        problems.append(f"Cites evidence ids no tool returned: {unknown_ids}")

    allowed = allowed_numbers(evidence)
    if invented := sorted(n for n in numbers(answer) - allowed if n >= MIN_CHECKED_NUMBER):
        problems.append(f"Numbers that appear in no tool result: {invented[:10]}")

    no_incident = NO_INCIDENT in found.get("summary", "").lower()
    causes = found.get("possible root causes", "")
    if not no_incident and causes and not EVIDENCE_ID.search(causes):
        problems.append("Possible root causes cite no evidence id (E1, S1...)")

    return problems


def tool_outputs(messages: list[BaseMessage]) -> list[str]:
    """The text every tool returned in a run, which is what a report is checked against."""
    return [m.content if isinstance(m.content, str) else str(m.content) for m in messages if isinstance(m, ToolMessage)]
