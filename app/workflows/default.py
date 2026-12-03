# Default workflow: the original sample agent (inspect a project, run its tests), and the reference example of typed input and output.
from app.core.langgraph import Workflow
from app.core.langgraph.tools import TOOLS
from app.schemas.default import DefaultInput, SuiteReport
from app.schemas.graph import AgentState

# The original sample agent: inspect a project and run its tests. RunResult.output is a SuiteReport.
WORKFLOW = Workflow(
    name="default",
    state_schema=AgentState,
    tools=TOOLS,
    prompt=(
        "Inspect the project in the folder given as project_dir and run its test suite. "
        "Explain any failures you find."
    ),
    input_schema=DefaultInput,  # {"input": {"project_dir": "..."}}, or {} for sample_project
    output_schema=SuiteReport,
)
