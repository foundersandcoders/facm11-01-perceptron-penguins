# Collects every v1 router into one, so app/main.py mounts a single router.
from fastapi import APIRouter

from app.api.v1 import runs, tino_logs, workflows, zim_incident

api_router = APIRouter()
api_router.include_router(workflows.router, prefix="/workflows", tags=["workflows"])
api_router.include_router(runs.router, prefix="/workflows", tags=["runs"])
api_router.include_router(zim_incident.router, prefix="/workflows/zim_incident", tags=["zim_incident"])
api_router.include_router(tino_logs.router, prefix="/tino", tags=["tino_logs"])  # prototype page + routes for the tino_log_* workflows
