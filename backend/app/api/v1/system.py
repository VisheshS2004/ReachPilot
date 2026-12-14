"""System configuration, daily quota, and Email MCP credit usage endpoints."""

import json
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.mcp_client import get_tool_by_name
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user_id
from app.schemas.run import ConfigResponse
from app.services.safety import get_daily_quota_status

router = APIRouter(tags=["system"])


@router.get("/config", response_model=ConfigResponse)
async def get_runtime_config(
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> ConfigResponse:
    """Return runtime safety flags and today's email quota stats for the UI."""
    quota = await get_daily_quota_status(db, user_id)
    return ConfigResponse(
        allow_send=settings.ALLOW_SEND,
        allow_risky_emails=settings.ALLOW_RISKY_EMAILS,
        max_emails_per_day=quota["limit"],
        emails_used_today=quota["used"],
        emails_remaining_today=quota["remaining"],
        contact_cooldown_days=settings.CONTACT_COOLDOWN_DAYS,
    )


def _annotate_credit_warnings(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Annotate monthly usage items with percent_used and >80% threshold warnings."""
    annotated: list[dict[str, Any]] = []
    for item in items:
        copy = dict(item)
        used = copy.get("used")
        limit = copy.get("limit")
        if isinstance(used, (int, float)) and isinstance(limit, (int, float)) and limit > 0:
            ratio = used / limit
            pct = round(ratio * 100, 1)
            copy["percent_used"] = pct
            if ratio > 0.8:
                provider = str(copy.get("provider", "provider")).title()
                copy["warning"] = (
                    f"{provider} usage is above 80% ({int(used)}/{int(limit)} credits used)."
                )
            else:
                copy["warning"] = None
        else:
            copy["percent_used"] = None
            copy["warning"] = None
        annotated.append(copy)
    return annotated


@router.get("/usage")
async def get_usage() -> list[dict[str, Any]]:
    """Return Email MCP get_credit_usage results with >80% usage warnings."""
    try:
        tool = await get_tool_by_name("get_credit_usage")
        raw = await tool.ainvoke({})
    except Exception:
        return []

    items: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for elem in raw:
            if isinstance(elem, dict) and "provider" in elem:
                items.append(elem)
            elif isinstance(elem, dict) and isinstance(elem.get("text"), str):
                try:
                    parsed = json.loads(elem["text"])
                    if isinstance(parsed, dict):
                        items.append(parsed)
                    elif isinstance(parsed, list):
                        items.extend(x for x in parsed if isinstance(x, dict))
                except json.JSONDecodeError:
                    continue
    elif isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                items.extend(x for x in parsed if isinstance(x, dict))
            elif isinstance(parsed, dict):
                items.append(parsed)
        except json.JSONDecodeError:
            pass
    return _annotate_credit_warnings(items)
