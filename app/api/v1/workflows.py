# GET /workflows: lists the registry, so callers can see which workflows they can run and what each takes and returns.
from fastapi import APIRouter

from app.schemas.run import WorkflowInfo
from app.workflows import WORKFLOWS

router = APIRouter()


@router.get("", response_model=list[WorkflowInfo])
async def list_workflows() -> list[WorkflowInfo]:
    """Every workflow by name, with its default prompt, tool names and input/output JSON Schemas."""
    return [
        WorkflowInfo(
            name=w.name,
            prompt=w.prompt,
            tools=[t.name for t in w.tools],
            input_schema=w.input_schema.model_json_schema() if w.input_schema else None,
            output_schema=w.output_schema.model_json_schema() if w.output_schema else None,
        )
        for w in WORKFLOWS.values()
    ]
