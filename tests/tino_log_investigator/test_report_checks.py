# Tests for the report checks: each rule on a small hand-written report, so a change to a rule shows up here first.
from app.services.report_checks import check_report

TOOL_OUTPUT = (
    '{"record_count": 1040, "message_evidence": [{"id": "E1", "count": 147, "line_number": 923, '
    '"first_seen": "2015-10-18 18:06:01,000"}], "top_sources": [{"id": "S1", "count": 147}]}'
)


def report(causes="RM unreachable, high confidence: E1 (147 times from line 923).", summary="The job lost the RM."):
    return (
        f"## Summary\n{summary}\n## Observations\n1,040 records; E1 at line 923, 2015-10-18 18:06:01.\n"
        f"## Possible root causes\n{causes}\n## Unknowns\nWhy the RM went away.\n"
        "## Recommended checks\nCheck the RM's own log for 18:06.\n"
    )


def test_a_grounded_report_passes():
    assert check_report(report(), [TOOL_OUTPUT]) == []


def test_missing_section():
    answer = report().replace("## Unknowns", "## Other")
    assert check_report(answer, [TOOL_OUTPUT]) == ["Missing sections: ['Unknowns']"]


def test_invented_number_is_caught():
    answer = report(causes="RM unreachable: E1, 7.3% of lines, 152 times.")
    assert check_report(answer, [TOOL_OUTPUT]) == ["Numbers that appear in no tool result: [152]"]


def test_unknown_evidence_id_is_caught():
    answer = report(causes="RM unreachable: E1 and E7.")
    assert check_report(answer, [TOOL_OUTPUT]) == ["Cites evidence ids no tool returned: ['E7']"]


def test_root_causes_must_cite_an_id():
    answer = report(causes="The ResourceManager was unreachable.")
    assert check_report(answer, [TOOL_OUTPUT]) == ["Possible root causes cite no evidence id (E1, S1...)"]


def test_no_incident_needs_no_citation():
    answer = report(causes="None", summary="No incident found: only INFO lines.")
    assert check_report(answer, [TOOL_OUTPUT]) == []
