"""LangGraph node extracting verbatim personalization hooks strictly from allowed_text."""

from pydantic import BaseModel, Field

from app.agent import llm as llm_module
from app.agent.nodes.common import call_with_retries, format_exception_detail
from app.agent.state import HookItem, Lead, LeadStatus, LeadSubgraphState
from app.core.config import settings
from app.prompts import render_prompt


class PersonalizeOutput(BaseModel):
    """Structured LLM output containing candidate personalization hooks."""

    hooks: list[HookItem] = Field(default_factory=list)


async def personalize(state: LeadSubgraphState) -> dict[str, Lead]:
    """Extract up to 3 hooks whose evidence is an exact substring of allowed_text."""
    lead = state["lead"].model_copy(deep=True)
    if lead.status != LeadStatus.PROFILE_READY:
        return {"lead": lead}

    allowed_text = lead.profile.allowed_text or ""
    if len(allowed_text.strip()) < settings.PERSONALIZE_MIN_CHARS:
        lead.hooks = []
        return {"lead": lead}

    try:
        prompt = render_prompt(
            "personalize",
            role=state.get("role", ""),
            allowed_text=allowed_text,
        )

        async def _call() -> PersonalizeOutput:
            model = llm_module.get_llm(
                temperature=0.0,
                max_tokens=settings.LLM_MAX_OUTPUT_TOKENS,
            )
            structured = model.with_structured_output(PersonalizeOutput)
            raw = await structured.ainvoke(prompt)
            return (
                raw
                if isinstance(raw, PersonalizeOutput)
                else PersonalizeOutput.model_validate(raw)
            )

        output = await call_with_retries(
            _call,
            max_retries=2,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
        )
        verified_hooks = [
            item
            for item in output.hooks
            if item.evidence and item.evidence in allowed_text
        ]
        lead.hooks = verified_hooks[:3]
    except Exception as exc:
        lead.status = LeadStatus.FAILED
        lead.error = f"personalize failed: {format_exception_detail(exc)}"

    return {"lead": lead}
