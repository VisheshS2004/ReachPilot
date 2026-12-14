"""Version 1 API router combining health, resume, run, safety, and system endpoints."""

from fastapi import APIRouter

from app.api.v1.health import router as health_router
from app.api.v1.resumes import router as resumes_router
from app.api.v1.runs import router as runs_router
from app.api.v1.safety import router as safety_router
from app.api.v1.system import router as system_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health_router)
api_router.include_router(resumes_router)
api_router.include_router(runs_router)
api_router.include_router(safety_router)
api_router.include_router(system_router)
