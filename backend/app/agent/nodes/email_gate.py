"""LangGraph node gating leads based on email verification status and ALLOW_RISKY_EMAILS."""

from app.agent.state import Lead, LeadStatus, LeadSubgraphState
from app.core.config import settings


async def email_gate(state: LeadSubgraphState) -> dict[str, Lead]:
    """Allow verified, user_provided, and (if enabled) risky emails to continue."""
    lead = state["lead"].model_copy(deep=True)
    if lead.status != LeadStatus.PENDING:
        return {"lead": lead}

    try:
        if lead.email_status in {"verified", "user_provided"}:
            return {"lead": lead}

        if lead.email_status == "risky":
            if settings.ALLOW_RISKY_EMAILS:
                return {"lead": lead}
            lead.status = LeadStatus.NEEDS_EMAIL
            lead.skip_reason = "Risky email disallowed (ALLOW_RISKY_EMAILS=false)."
            return {"lead": lead}

        lead.status = LeadStatus.NEEDS_EMAIL
        if lead.email_status == "manual":
            lead.skip_reason = "Manual email lookup required."
        else:
            lead.skip_reason = "No usable email found."
    except Exception as exc:
        lead.status = LeadStatus.FAILED
        lead.error = f"email_gate failed: {exc}"

    return {"lead": lead}
