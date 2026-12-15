"""FastAPI application entrypoint with logging, tracing, rate limiting, CORS, and lifespan."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agent.checkpointer import close_checkpointer, init_checkpointer
from app.api.v1 import api_router
from app.core.auth import ApiKeyAuthMiddleware
from app.core.config import settings
from app.core.logging import configure_langsmith_tracing, configure_logging
from app.core.rate_limit import RateLimitMiddleware

configure_logging()
configure_langsmith_tracing()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize LangGraph checkpointer on startup and close pools on shutdown."""
    await init_checkpointer()
    try:
        yield
    finally:
        await close_checkpointer()


app = FastAPI(
    title="Outreach Agent API",
    version="0.1.0",
    description="Backend API for Outreach Agent.",
    lifespan=lifespan,
)

app.add_middleware(RateLimitMiddleware)
app.add_middleware(ApiKeyAuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)
