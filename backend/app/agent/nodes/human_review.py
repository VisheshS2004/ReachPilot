"""LangGraph human_review node pausing for approval/edits via interrupt()."""

from typing import Any

from langgraph.types import interrupt

from app.agent.nodes.critique import run_deterministic_checks
from app.agent.state import AgentState, EmailDraft, Lead, LeadStatus


def _extract_decisions(payload: Any) -> dict[str, dict[str, Any]]:
    raw_list: list[Any]
    if isinstance(payload, dict):
        raw_list = list(payload.get("decisions") or [])
    elif isinstance(payload, list):
        raw_list = payload
    else:
        raw_list = []

    by_id: dict[str, dict[str, Any]] = {}
    for item in raw_list:
        if isinstance(item, dict) and item.get("lead_id"):
            by_id[str(item["lead_id"])] = item
    return by_id


async def human_review(state: AgentState) -> dict[str, Any]:
    """Pause via interrupt() for leads in drafted/needs_attention and apply decisions."""
    leads = state.get("leads") or {}
    reviewable = [
        lead
        for lead in leads.values()
        if lead.status in {LeadStatus.DRAFTED, LeadStatus.NEEDS_ATTENTION}
    ]
    if not reviewable:
        return {}

    review_payload = {
        "run_id": state.get("run_id"),
        "leads": [
            {
                "lead_id": lead.lead_id,
                "url": lead.url,
                "email": lead.email,
                "email_status": lead.email_status,
                "status": str(lead.status.value),
                "selected_resume_id": lead.selected_resume_id,
                "subject": lead.draft.subject if lead.draft else None,
                "body": lead.draft.body if lead.draft else None,
                "critique_issues": lead.critique_issues,
            }
            for lead in reviewable
        ],
    }

    resume_value = interrupt(review_payload)
    decisions_by_id = _extract_decisions(resume_value)

    updated: dict[str, Lead] = {}
    for lead in reviewable:
        copy = lead.model_copy(deep=True)
        decision = decisions_by_id.get(copy.lead_id)
        if decision is None:
            copy.status = LeadStatus.SKIPPED
            copy.skip_reason = "No review decision provided."
            updated[copy.lead_id] = copy
            continue

        action = str(decision.get("action", "skip")).lower()
        if action != "approve":
            copy.status = LeadStatus.SKIPPED
            copy.skip_reason = "Skipped during human review."
            updated[copy.lead_id] = copy
            continue

        if copy.email_status == "risky" and not decision.get("acknowledge_risky"):
            copy.status = LeadStatus.SKIPPED
            copy.skip_reason = "Risky email approved without acknowledge_risky=true."
            updated[copy.lead_id] = copy
            continue

        if decision.get("resume_id"):
            copy.selected_resume_id = str(decision["resume_id"])

        new_subject = decision.get("subject")
        new_body = decision.get("body")
        edited = False
        if copy.draft is not None and (new_subject is not None or new_body is not None):
            copy.draft = EmailDraft(
                subject=(new_subject if new_subject is not None else copy.draft.subject).strip(),
                body=(new_body if new_body is not None else copy.draft.body).strip(),
            )
            edited = True
        elif new_subject is not None and new_body is not None:
            copy.draft = EmailDraft(subject=str(new_subject).strip(), body=str(new_body).strip())
            edited = True

        if edited and copy.draft is not None:
            warnings = run_deterministic_checks(copy.draft, copy.profile.first_name)
            copy.critique_issues = warnings
            copy.critique_notes = "; ".join(warnings) if warnings else None

        copy.status = LeadStatus.APPROVED
        updated[copy.lead_id] = copy

    result: dict[str, Any] = {"leads": updated}
    if isinstance(resume_value, dict) and resume_value.get("send_mode") in {"draft", "send"}:
        result["send_mode"] = resume_value["send_mode"]
    return result
