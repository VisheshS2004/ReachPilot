"""LangGraph node normalizing, deduplicating, and capping incoming lead URLs."""

from uuid import NAMESPACE_URL, uuid5

from app.agent.state import AgentState, Lead, LeadInput, LeadStatus
from app.core.config import settings
from mcp_servers.profile_provider import normalize_linkedin_url


def _clean_opt(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _merge_inputs(first: LeadInput, second: LeadInput) -> LeadInput:
    """Merge two LeadInput records, keeping the first non-empty value for each field."""
    return LeadInput(
        url=first.url,
        name=_clean_opt(first.name) or _clean_opt(second.name),
        company=_clean_opt(first.company) or _clean_opt(second.company),
        title=_clean_opt(first.title) or _clean_opt(second.title),
        email=_clean_opt(first.email) or _clean_opt(second.email),
        notes=_clean_opt(first.notes) or _clean_opt(second.notes),
    )


async def validate_input(state: AgentState) -> dict[str, dict[str, Lead]]:
    """Normalize LinkedIn URLs, dedupe by normalized URL, and cap at MAX_URLS_PER_RUN."""
    leads_by_key: dict[str, Lead] = {}
    ordered_keys: list[str] = []

    run_id = state.get("run_id", "")
    for idx, raw_input in enumerate(state.get("lead_inputs", [])):
        cleaned_input = LeadInput(
            url=raw_input.url.strip(),
            name=_clean_opt(raw_input.name),
            company=_clean_opt(raw_input.company),
            title=_clean_opt(raw_input.title),
            email=_clean_opt(raw_input.email),
            notes=_clean_opt(raw_input.notes),
        )
        try:
            normalized_url = normalize_linkedin_url(cleaned_input.url)
        except Exception as exc:
            seed = f"{run_id}:{idx}:{cleaned_input.url or idx}"
            lead_id = f"invalid_{idx}_{uuid5(NAMESPACE_URL, seed).hex[:8]}"
            if len(ordered_keys) >= settings.MAX_URLS_PER_RUN:
                break
            leads_by_key[lead_id] = Lead(
                lead_id=lead_id,
                input=cleaned_input,
                url=cleaned_input.url,
                status=LeadStatus.INVALID_URL,
                skip_reason=str(exc),
            )
            ordered_keys.append(lead_id)
            continue

        if normalized_url in leads_by_key:
            existing = leads_by_key[normalized_url]
            existing.input = _merge_inputs(existing.input, cleaned_input)
            continue

        if len(ordered_keys) >= settings.MAX_URLS_PER_RUN:
            break

        lead_id = f"lead_{uuid5(NAMESPACE_URL, f'{run_id}:{normalized_url}').hex[:12]}"
        leads_by_key[normalized_url] = Lead(
            lead_id=lead_id,
            input=cleaned_input,
            url=normalized_url,
            status=LeadStatus.PENDING,
        )
        ordered_keys.append(normalized_url)

    return {"leads": {lead.lead_id: lead for lead in leads_by_key.values()}}
