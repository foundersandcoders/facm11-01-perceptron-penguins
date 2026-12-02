# POST /workflows/{name}/runs: runs one workflow and returns its RunResult, whether it succeeded or failed.
from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from app.schemas.run import RunRequest, RunResult
from app.workflows import WORKFLOWS

router = APIRouter()


@router.post("/{name}/runs", response_model=RunResult)
async def run_workflow(name: str, request: RunRequest) -> RunResult:
    """404 if the workflow doesn't exist, 422 if the input doesn't fit it, otherwise 200 with the RunResult."""
    workflow = WORKFLOWS.get(name)
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"No workflow called '{name}'. See GET /workflows.")

    try:
        return await workflow.execute(request.input, request.prompt)  # a failed run is a RunResult, not an error
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.errors(include_url=False, include_context=False))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
