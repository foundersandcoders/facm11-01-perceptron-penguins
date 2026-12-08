# Typed input and output for the default workflow, the reference example of Workflow(input_schema=..., output_schema=...).
from pydantic import BaseModel, Field


class DefaultInput(BaseModel):
    """What to test. Every field has a default, so an empty request still runs."""

    project_dir: str = Field("sample_project", description="Folder holding the project, relative to the repo root.")


class FailingTest(BaseModel):
    """One test that failed, and why."""

    test: str = Field(description="Test name, e.g. test_divide")
    file: str = Field(description="File the bug is in, e.g. sample_project/calculator.py")
    # Claude guessed this (8, not 11) in the first live run: read_file shows no line numbers. Null beats a guess.
    line: int | None = Field(
        None, description="Line of the bug, only if a tool result showed that line number; otherwise null. Never estimate."
    )
    cause: str = Field(description="One sentence: what the code does wrong")


class SuiteReport(BaseModel):
    """The result of running a project's tests."""

    passed: int = Field(description="Number of tests that passed")
    failed: int = Field(description="Number of tests that failed")
    failures: list[FailingTest] = Field(default_factory=list)
    summary: str = Field(description="Two sentences at most")
