"""LangGraph node choosing the best resume for a profile_ready lead."""

from pydantic import BaseModel, Field

from app.agent import llm as llm_module
from app.agent.nodes.common import call_with_retries, format_exception_detail
from app.agent.state import Lead, LeadStatus, LeadSubgraphState, ResumeInfo
from app.core.config import settings
from app.prompts import render_prompt


class SelectResumeOutput(BaseModel):
    """Structured LLM decision selecting the best resume for a lead."""

    resume_id: str
    reason: str
    confidence: float = Field(ge=0.0, le=1.0)
    runner_up_id: str | None = None


def _default_resume(resumes: list[ResumeInfo]) -> ResumeInfo:
    for resume in resumes:
        if resume.is_default:
            return resume
    return resumes[0]


def _format_resumes_block(resumes: list[ResumeInfo]) -> str:
    blocks: list[str] = []
    for r in resumes:
        skills_text = ", ".join(r.skills or []) or "N/A"
        domains_text = ", ".join(r.domains or []) or "N/A"
        blocks.append(
            f"- resume_id: {r.id}\n"
            f"  label: {r.label}\n"
            f"  summary: {r.summary or 'N/A'}\n"
            f"  skills: {skills_text}\n"
            f"  domains: {domains_text}\n"
            f"  text_excerpt: {r.text[:1500]}"
        )
    return "\n".join(blocks)


async def select_resume(state: LeadSubgraphState) -> dict[str, Lead]:
    """Select the best resume via pinning, single-resume shortcut, or LLM scoring."""
    lead = state["lead"].model_copy(deep=True)
    if lead.status != LeadStatus.PROFILE_READY:
        return {"lead": lead}

    resumes = state.get("resumes") or []
    if not resumes:
        lead.status = LeadStatus.FAILED
        lead.error = "No resumes available for selection."
        return {"lead": lead}

    try:
        resume_mode = state.get("resume_mode", "auto")
        pinned_id = state.get("pinned_resume_id")
        valid_ids = {str(r.id) for r in resumes}

        if resume_mode == "pinned" and pinned_id:
            if pinned_id in valid_ids:
                lead.selected_resume_id = pinned_id
                lead.resume_reason = "Pinned resume selected by user."
                lead.resume_confidence = 1.0
                return {"lead": lead}

        if len(resumes) == 1:
            lead.selected_resume_id = str(resumes[0].id)
            lead.resume_reason = "Only one resume available."
            lead.resume_confidence = 1.0
            return {"lead": lead}

        prompt = render_prompt(
            "select_resume",
            role=state.get("role", ""),
            job_description=state.get("job_description") or "N/A",
            recipient_title=lead.profile.title or "Unknown",
            recipient_company=lead.profile.company or "Unknown",
            recipient_notes=lead.profile.notes or "None",
            resumes_block=_format_resumes_block(resumes),
        )

        async def _call() -> SelectResumeOutput:
            model = llm_module.get_llm(
                temperature=0.0,
                max_tokens=settings.LLM_MAX_OUTPUT_TOKENS,
            )
            structured = model.with_structured_output(SelectResumeOutput)
            raw = await structured.ainvoke(prompt)
            return (
                raw
                if isinstance(raw, SelectResumeOutput)
                else SelectResumeOutput.model_validate(raw)
            )

        decision = await call_with_retries(
            _call,
            max_retries=2,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
        )
        default_res = _default_resume(resumes)

        if decision.resume_id not in valid_ids:
            lead.selected_resume_id = str(default_res.id)
            lead.resume_reason = (
                f"Fallback to default resume ({default_res.label}): "
                f"model returned unknown resume_id '{decision.resume_id}'."
            )
            lead.resume_confidence = decision.confidence
            lead.runner_up_resume_id = None
            return {"lead": lead}

        if decision.confidence < settings.SELECT_MIN_CONFIDENCE:
            lead.selected_resume_id = str(default_res.id)
            lead.resume_reason = (
                f"Fallback to default resume ({default_res.label}): "
                f"confidence {decision.confidence:.2f} below threshold "
                f"{settings.SELECT_MIN_CONFIDENCE:.2f}. {decision.reason}"
            )
            lead.resume_confidence = decision.confidence
            lead.runner_up_resume_id = (
                decision.runner_up_id if decision.runner_up_id in valid_ids else None
            )
            return {"lead": lead}

        lead.selected_resume_id = decision.resume_id
        lead.resume_reason = decision.reason.strip()
        lead.resume_confidence = decision.confidence
        lead.runner_up_resume_id = (
            decision.runner_up_id if decision.runner_up_id in valid_ids else None
        )
    except Exception as exc:
        lead.status = LeadStatus.FAILED
        lead.error = f"select_resume failed: {format_exception_detail(exc)}"

    return {"lead": lead}
