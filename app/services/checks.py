# Checks a workflow can run on Claude's final answer (Workflow(checks=[...])): plain functions, answer + evidence in,
# problems out, so "don't invent numbers" is measured, not just asked for. From Tino's report_checks.
import re

MIN_CHECKED_NUMBER = 10  # smaller numbers are mostly prose ("3 tests", "step 2"), so they aren't checked
# 1,040 or 923 or 2015; a number inside a word (blk_123) is still a number; digits after a decimal point aren't
NUMBER = re.compile(r"(?<![\d.])(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)")


def _numbers(text: str) -> set[int]:
    return {int(n.replace(",", "")) for n in NUMBER.findall(text)}


def numbers_from_tools(answer: str, evidence: list[str]) -> list[str]:
    """Numbers of 10 or more in the answer that appear in no tool result (or the prompt).

    Evidence is read both ways: "09:03:50,123" is a timestamp (50 and 123), and "1,040" a count.
    """
    text = "\n".join(evidence)
    allowed = _numbers(text) | {int(n) for n in re.findall(r"\d+", text)}
    invented = sorted(n for n in _numbers(answer) - allowed if n >= MIN_CHECKED_NUMBER)
    return [f"Numbers that appear in no tool result: {invented[:10]}"] if invented else []
