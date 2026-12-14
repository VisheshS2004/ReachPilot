"""Deep healthcheck endpoint verifying database, all 3 MCP servers, and LLM config."""

import asyncio
import os
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db

router = APIRouter(tags=["health"])

_PROVIDER_KEY_MAP: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "google_genai": ("GOOGLE_API_KEY", "GEMINI_API_KEY"),
    "google_vertexai": ("GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_CLOUD_PROJECT"),
    "groq": ("GROQ_API_KEY",),
    "mistralai": ("MISTRAL_API_KEY",),
    "cohere": ("COHERE_API_KEY",),
}


async def check_mcp_server(name: str, url: str) -> dict[str, Any]:
    """Probe a streamable HTTP MCP server endpoint for reachability."""
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            resp = await client.get(url)
        return {
            "name": name,
            "ok": resp.status_code < 500,
            "status_code": resp.status_code,
        }
    except Exception as exc:
        return {
            "name": name,
            "ok": False,
            "error": type(exc).__name__,
        }


def check_llm_configured() -> dict[str, Any]:
    """Verify LLM_MODEL is set and the matching provider API key env var is non-empty."""
    settings.sync_env_keys()
    model_spec = (settings.LLM_MODEL or "").strip()
    if not model_spec or ":" not in model_spec:
        return {
            "configured": False,
            "model": model_spec or None,
            "reason": "LLM_MODEL must use 'provider:model' format.",
        }

    provider, _ = model_spec.split(":", 1)
    env_names = _PROVIDER_KEY_MAP.get(provider.lower(), ())
    if not env_names:
        return {"configured": True, "model": model_spec}

    has_key = any(bool(os.environ.get(name, "").strip()) for name in env_names)
    return {
        "configured": has_key,
        "model": model_spec,
        **({"missing_env": list(env_names)} if not has_key else {}),
    }


@router.get("/health")
async def health_check(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    """Check DB connectivity, all 3 MCP servers, and LLM configuration."""
    db_ok = False
    db_error: str | None = None
    try:
        await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        db_error = type(exc).__name__

    mcp_results = await asyncio.gather(
        check_mcp_server("profile", settings.PROFILE_MCP_URL),
        check_mcp_server("email", settings.EMAIL_MCP_URL),
        check_mcp_server("mail", settings.MAIL_MCP_URL),
    )
    mcp_map = {item["name"]: item for item in mcp_results}
    llm_check = check_llm_configured()

    all_ok = db_ok and all(item["ok"] for item in mcp_results) and bool(llm_check["configured"])
    return {
        "status": "ok" if all_ok else "degraded",
        "checks": {
            "database": {"ok": db_ok, **({"error": db_error} if db_error else {})},
            "mcp_servers": mcp_map,
            "llm": llm_check,
        },
    }
