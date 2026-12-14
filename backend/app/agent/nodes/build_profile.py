"""LangGraph node merging profile sources and constructing grounded allowed_text."""

from typing import Any

from app.agent.mcp_client import get_tool_by_name
from app.agent.nodes.common import call_with_retries, format_exception_detail, parse_tool_payload
from app.agent.state import Lead, LeadProfile, LeadStatus, LeadSubgraphState
from app.core.config import settings

FREE_EMAIL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "ymail.com",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "msn.com",
    "icloud.com",
    "me.com",
    "mac.com",
    "proton.me",
    "protonmail.com",
    "aol.com",
    "gmx.com",
    "yandex.com",
    "zoho.com",
}


def _first_non_empty(*values: str | None) -> str | None:
    for val in values:
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _domain_from_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    domain = email.rsplit("@", 1)[-1].strip().lower()
    if not domain or domain in FREE_EMAIL_DOMAINS:
        return None
    return domain


def _build_allowed_text(profile: LeadProfile) -> str:
    """Join all grounded profile facts and user notes into allowed_text."""
    parts: list[str] = []
    field_labels = [
        ("Name", profile.name),
        ("Title", profile.title),
        ("Company", profile.company),
        ("Company Domain", profile.company_domain),
        ("Location", profile.location),
        ("About", profile.about),
        ("Notes", profile.notes),
    ]
    for label, value in field_labels:
        if value:
            parts.append(f"{label}: {value}")
    return "\n".join(parts)


async def build_profile(state: LeadSubgraphState) -> dict[str, Lead]:
    """Merge user fields > email person > Profile MCP and build grounded allowed_text."""
    lead = state["lead"].model_copy(deep=True)
    if lead.status != LeadStatus.PENDING:
        return {"lead": lead}

    try:
        mcp_profile: dict[str, Any] = {}
        if settings.PROFILE_PROVIDER != "manual":
            try:
                tool = await get_tool_by_name("get_profile")
                raw = await call_with_retries(
                    lambda: tool.ainvoke({"linkedin_url": lead.url}),
                    max_retries=2,
                    timeout_seconds=settings.MCP_CALL_TIMEOUT_SECONDS,
                )
                parsed = parse_tool_payload(raw)
                if parsed.get("found"):
                    mcp_profile = parsed
            except Exception:
                mcp_profile = {}

        person = lead.person if isinstance(lead.person, dict) else {}

        name = _first_non_empty(
            lead.input.name,
            person.get("full_name"),
            mcp_profile.get("name"),
        )
        first_name = name.split()[0] if name else None
        title = _first_non_empty(
            lead.input.title,
            person.get("title"),
            mcp_profile.get("title"),
            mcp_profile.get("headline"),
        )
        company = _first_non_empty(
            lead.input.company,
            person.get("company"),
            mcp_profile.get("company"),
        )
        company_domain = _first_non_empty(
            person.get("company_domain"),
            mcp_profile.get("company_domain"),
            _domain_from_email(lead.email),
        )
        location = _first_non_empty(
            person.get("location"),
            mcp_profile.get("location"),
        )
        about = _first_non_empty(mcp_profile.get("about"))
        notes = _first_non_empty(lead.input.notes)

        profile = LeadProfile(
            name=name,
            first_name=first_name,
            title=title,
            company=company,
            company_domain=company_domain,
            location=location,
            about=about,
            notes=notes,
        )
        profile.allowed_text = _build_allowed_text(profile)
        lead.profile = profile

        if not name:
            lead.status = LeadStatus.NEEDS_DETAILS
            lead.skip_reason = "Recipient name is missing; provide user-entered details."
        else:
            lead.status = LeadStatus.PROFILE_READY
    except Exception as exc:
        lead.status = LeadStatus.FAILED
        lead.error = f"build_profile failed: {format_exception_detail(exc)}"

    return {"lead": lead}
