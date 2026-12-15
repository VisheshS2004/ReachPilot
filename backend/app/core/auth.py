"""Optional shared-secret API access middleware for public internet deployments."""

import hmac

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.config import settings

_EXEMPT_PATHS = {"/api/v1/health", "/docs", "/openapi.json", "/redoc"}


def _extract_token(request: Request) -> str:
    header_key = request.headers.get("x-api-key", "").strip()
    if header_key:
        return header_key
    auth = request.headers.get("authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.query_params.get("api_key", "").strip()


class ApiKeyAuthMiddleware(BaseHTTPMiddleware):
    """Require API_SECRET_KEY via header or query param when configured in env."""

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        expected = settings.API_SECRET_KEY.strip()
        if not expected or request.method == "OPTIONS":
            return await call_next(request)

        path = request.url.path
        if path in _EXEMPT_PATHS or not path.startswith("/api/"):
            return await call_next(request)

        provided = _extract_token(request)
        if not provided or not hmac.compare_digest(provided, expected):
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid or missing API key."},
            )

        return await call_next(request)
