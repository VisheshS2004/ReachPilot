"""LangGraph node drafting a short grounded outreach email from profile and resume."""

from app.agent import llm as llm_module
from app.agent.nodes.common import call_with_retries, format_exception_detail
from app.agent.state import EmailDraft, Lead, LeadStatus, LeadSubgraphState, ResumeInfo
from app.core.config import settings
from app.prompts import render_prompt


def _find_selected_resume(resumes: list[ResumeInfo], selected_id: str | None) -> ResumeInfo:
    if selected_id:
        for resume in resumes:
            if str(resume.id) == selected_id:
                return resume
    return resumes[0]


async def draft_email(state: LeadSubgraphState) -> dict[str, Lead]:
    """Generate a grounded outreach email subject and body using the selected resume."""
    lead = state["lead"].model_copy(deep=True)
    if lead.status != LeadStatus.PROFILE_READY:
        return {"lead": lead}

    resumes = state.get("resumes") or []
    if not resumes:
        lead.status = LeadStatus.FAILED
        lead.error = "No resumes available for drafting."
        return {"lead": lead}

    try:
        selected = _find_selected_resume(resumes, lead.selected_resume_id)
        if lead.selected_resume_id is None:
            lead.selected_resume_id = str(selected.id)

        signoff_name = selected.candidate_name or settings.USER_DISPLAY_NAME
        if lead.hooks:
            first_hook = lead.hooks[0]
            hooks_block = f"- Hook: {first_hook.hook}\n  Evidence: {first_hook.evidence}"
        else:
            hooks_block = (
                "None — use a role-focused opening with NO personal claims about the recipient."
            )

        critique_text = (
            "\n".join(f"- {issue}" for issue in lead.critique_issues)
            if lead.critique_issues
            else "None"
        )

        prompt = render_prompt(
            "draft_email",
            role=state.get("role", ""),
            job_description=state.get("job_description") or "N/A",
            tone=state.get("tone", "professional"),
            first_name=lead.profile.first_name or lead.profile.name or "there",
            name=lead.profile.name or "Unknown",
            title=lead.profile.title or "Unknown",
            company=lead.profile.company or "Unknown",
            allowed_text=lead.profile.allowed_text or "None",
            hooks_block=hooks_block,
            resume_label=selected.label,
            signoff_name=signoff_name,
            resume_text=selected.text,
            critique_issues=critique_text,
            instruction=state.get("instruction") or "None",
        )

        async def _call() -> EmailDraft:
            model = llm_module.get_llm(
                temperature=settings.LLM_DRAFT_TEMPERATURE,
                max_tokens=settings.LLM_MAX_OUTPUT_TOKENS,
            )
            structured = model.with_structured_output(EmailDraft)
            raw = await structured.ainvoke(prompt)
            return raw if isinstance(raw, EmailDraft) else EmailDraft.model_validate(raw)

        draft = await call_with_retries(
            _call,
            max_retries=2,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
        )
        lead.draft = EmailDraft(subject=draft.subject.strip(), body=draft.body.strip())
    except Exception as exc:
        lead.status = LeadStatus.FAILED
        lead.error = f"draft_email failed: {format_exception_detail(exc)}"

    return {"lead": lead}
