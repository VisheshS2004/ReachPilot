"""LangGraph node resolving each lead's email via user input or the Email MCP tool."""

from email_validator import EmailNotValidError, validate_email

from app.agent.mcp_client import get_tool_by_name
from app.agent.nodes.common import call_with_retries, format_exception_detail, parse_tool_payload
from app.agent.state import Lead, LeadStatus, LeadSubgraphState
from app.core.config import settings


async def resolve_email(state: LeadSubgraphState) -> dict[str, Lead]:
    """Validate a user-supplied email or query the Email MCP find_email tool."""
    lead = state["lead"].model_copy(deep=True)
    if lead.status != LeadStatus.PENDING:
        return {"lead": lead}

    try:
        if lead.input.email:
            try:
                validated = validate_email(lead.input.email, check_deliverability=False)
            except EmailNotValidError as exc:
                lead.status = LeadStatus.NEEDS_EMAIL
                lead.skip_reason = f"Invalid user-supplied email: {exc}"
                return {"lead": lead}

            lead.email = validated.normalized
            lead.email_status = "user_provided"
            lead.email_provider = "user"
            return {"lead": lead}

        first_name: str | None = None
        last_name: str | None = None
        if lead.input.name:
            parts = lead.input.name.split()
            if parts:
                first_name = parts[0]
            if len(parts) > 1:
                last_name = " ".join(parts[1:])

        tool_args: dict[str, object] = {"linkedin_url": lead.url}
        if first_name:
            tool_args["first_name"] = first_name
        if last_name:
            tool_args["last_name"] = last_name

        tool = await get_tool_by_name("find_email")
        raw = await call_with_retries(
            lambda: tool.ainvoke(tool_args),
            max_retries=2,
            timeout_seconds=settings.MCP_CALL_TIMEOUT_SECONDS,
        )
        payload = parse_tool_payload(raw)

        lead.email = payload.get("email")
        lead.email_status = payload.get("status")
        lead.email_provider = payload.get("provider")
        lead.provider_trail = list(payload.get("provider_trail") or [])
        lead.person = payload.get("person")
        lead.manual_lookup_url = payload.get("manual_lookup_url")
    except Exception as exc:
        lead.status = LeadStatus.FAILED
        lead.error = f"resolve_email failed: {format_exception_detail(exc)}"

    return {"lead": lead}
