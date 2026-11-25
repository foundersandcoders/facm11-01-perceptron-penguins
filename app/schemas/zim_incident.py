# Request and response types for the zim_incident routes (e.g. find-user), so FastAPI validates and documents them.
from pydantic import BaseModel, Field


class FindUserRequest(BaseModel):
    """Body of POST /workflows/zim_incident/find-user. In the body, not the URL, so the email stays out of access logs."""

    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", examples=["someone@example.com"])


class FindUserResponse(BaseModel):
    """Every Cognito user with that email (usually one)."""

    email: str
    pool: str
    users: list[dict]  # username, status, enabled, created, updated, attributes, groups, mfa, links.cognito_console
