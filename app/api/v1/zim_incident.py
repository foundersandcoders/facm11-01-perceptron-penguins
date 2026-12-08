# POST /workflows/zim_incident/find-user: a direct, read-only Cognito lookup by email; no Claude run, so it's fast and free.
from fastapi import APIRouter, HTTPException

from app.core.langgraph.tools.cognito_lookup_user import find_users
from app.schemas.zim_incident import FindUserRequest, FindUserResponse
from app.services.trace_logger import log

router = APIRouter()

POOL = "zim"


@router.post("/find-user", response_model=FindUserResponse)
def find_user(request: FindUserRequest) -> FindUserResponse:
    """Find a user by email. 404 if there's no match, 502 if AWS fails (e.g. expired SSO). Sync def: boto3 blocks, so FastAPI runs it in a thread."""
    try:
        users = find_users(request.email, POOL)
    except Exception as e:
        log(f"find-user failed: {type(e).__name__}", "error")
        raise HTTPException(status_code=502, detail=f"Error: {type(e).__name__}: {e}")

    log(f"find-user: {len(users)} match(es)")  # no email here: keep PII out of the terminal
    if not users:
        raise HTTPException(status_code=404, detail=f"No user found for {request.email} in pool {POOL}")
    return FindUserResponse(email=request.email, pool=POOL, users=users)
