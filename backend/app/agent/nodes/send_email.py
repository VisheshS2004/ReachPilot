"""LangGraph send_email node creating drafts or sending approved leads via send_service."""

from typing import Literal
from uuid import UUID

from app.agent.state import AgentState, Lead, LeadStatus
from app.core.logging import log_context
from app.services.send_service import send_lead


def _parse_uuid(value: str | None) -> UUID | None:
    if not value:
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


async def send_email(state: AgentState) -> dict[str, dict[str, Lead]]:
    """Process all approved leads through send_lead with safety enforcement and isolation."""
    leads = state.get("leads") or {}
    approved = [lead for lead in leads.values() if lead.status == LeadStatus.APPROVED]
    if not approved:
        return {}

    send_mode: Literal["draft", "send"] = state.get("send_mode", "draft")
    resumes = state.get("resumes") or []
    run_id = _parse_uuid(state.get("run_id"))

    results: list[Lead] = []
    with log_context(run_id=state.get("run_id")):
        for lead in approved:
            try:
                outcome = await send_lead(
                    lead,
                    send_mode=send_mode,
                    resumes=resumes,
                    run_id=run_id,
                )
            except Exception as exc:
                outcome = lead.model_copy(deep=True)
                outcome.status = LeadStatus.SEND_FAILED
                outcome.error = f"Unexpected send failure: {exc}"
            results.append(outcome)
    return {"leads": {item.lead_id: item for item in results}}
