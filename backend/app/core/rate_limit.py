"""In-memory sliding-window HTTP rate limiting middleware for the FastAPI backend."""

import asyncio
import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.config import settings

_REQUEST_LOG: dict[str, deque[float]] = defaultdict(deque)
_RATE_LOCK = asyncio.Lock()

_EXEMPT_PATHS = {"/api/v1/health", "/docs", "/openapi.json", "/redoc"}


def reset_rate_limiter() -> None:
    """Clear stored rate-limit buckets (for isolated tests)."""
    _REQUEST_LOG.clear()


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window per-IP rate limiter rejecting bursts with HTTP 429."""

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        if not settings.RATE_LIMIT_ENABLED or request.url.path in _EXEMPT_PATHS:
            return await call_next(request)

        now = time.monotonic()
        window = max(1, settings.RATE_LIMIT_WINDOW_SECONDS)
        limit = max(1, settings.RATE_LIMIT_REQUESTS)
        cutoff = now - window
        key = _client_key(request)

        async with _RATE_LOCK:
            bucket = _REQUEST_LOG[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(window - (now - bucket[0])) + 1)
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Please retry shortly."},
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)

        return await call_next(request)
