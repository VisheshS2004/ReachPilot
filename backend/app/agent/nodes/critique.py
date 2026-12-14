"""LangGraph node performing deterministic quality checks and LLM groundedness critique."""

import re

from pydantic import BaseModel, Field

from app.agent import llm as llm_module
from app.agent.nodes.common import call_with_retries, format_exception_detail
from app.agent.nodes.draft_email import _find_selected_resume
from app.agent.state import EmailDraft, Lead, LeadStatus, LeadSubgraphState
from app.core.config import settings
from app.prompts import load_spam_phrases, render_prompt

_PLACEHOLDER_RE = re.compile(r"(\[[^\[\]]+\]|\{\{.*?\}\})")
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F900-\U0001F9FF"
    "\U0001FA70-\U0001FAFF"
    "\u2600-\u26FF"
    "\u2700-\u27BF"
    "]"
)
_ATTACHMENT_KEYWORDS = ("attach", "attached", "attachment", "enclosed")


class CritiqueOutput(BaseModel):
    """Structured LLM groundedness review result."""

    passed: bool
    issues: list[str] = Field(default_factory=list)


def run_deterministic_checks(draft: EmailDraft, first_name: str | None) -> list[str]:
    """Check subject length, word count, placeholders, emojis, spam, attachment, and name."""
    issues: list[str] = []
    subject = draft.subject.strip()
    body = draft.body.strip()

    if not subject:
        issues.append("Subject is empty.")
    elif len(subject) > 60:
        issues.append(f"Subject exceeds 60 characters ({len(subject)} chars).")

    word_count = len(body.split())
    if word_count == 0:
        issues.append("Email body is empty.")
    elif word_count > 120:
        issues.append(f"Email body exceeds 120 words ({word_count} words).")

    combined = f"{subject}\n{body}"
    if _PLACEHOLDER_RE.search(combined):
        issues.append("Draft contains unresolved placeholder brackets or braces.")

    if _EMOJI_RE.search(combined):
        issues.append("Draft contains emoji characters.")

    lowered = combined.lower()
    for phrase in load_spam_phrases():
        if phrase in lowered:
            issues.append(f"Draft contains spam phrase: '{phrase}'.")

    body_lower = body.lower()
    if not any(kw in body_lower for kw in _ATTACHMENT_KEYWORDS):
        issues.append("Draft does not mention that the resume is attached.")

    if first_name and first_name.lower() not in body_lower:
        issues.append(f"Draft greeting does not include recipient first name '{first_name}'.")

    return issues


async def critique(state: LeadSubgraphState) -> dict[str, Lead]:
    """Run deterministic and LLM groundedness checks, triggering up to 2 revisions."""
    lead = state["lead"].model_copy(deep=True)
    if lead.status != LeadStatus.PROFILE_READY:
        return {"lead": lead}

    if lead.draft is None:
        lead.status = LeadStatus.FAILED
        lead.error = "No email draft available for critique."
        return {"lead": lead}

    resumes = state.get("resumes") or []
    if not resumes:
        lead.status = LeadStatus.FAILED
        lead.error = "No resumes available for critique."
        return {"lead": lead}

    try:
        det_issues = run_deterministic_checks(lead.draft, lead.profile.first_name)

        selected = _find_selected_resume(resumes, lead.selected_resume_id)
        hooks_block = (
            "\n".join(f"- {h.hook} (evidence: {h.evidence})" for h in lead.hooks)
            if lead.hooks
            else "None"
        )
        prompt = render_prompt(
            "critique",
            name=lead.profile.name or "Unknown",
            title=lead.profile.title or "Unknown",
            company=lead.profile.company or "Unknown",
            allowed_text=lead.profile.allowed_text or "None",
            hooks_block=hooks_block,
            resume_text=selected.text,
            subject=lead.draft.subject,
            body=lead.draft.body,
        )

        async def _call() -> CritiqueOutput:
            model = llm_module.get_llm(
                temperature=0.0,
                max_tokens=settings.LLM_MAX_OUTPUT_TOKENS,
            )
            structured = model.with_structured_output(CritiqueOutput)
            raw = await structured.ainvoke(prompt)
            return raw if isinstance(raw, CritiqueOutput) else CritiqueOutput.model_validate(raw)

        llm_review = await call_with_retries(
            _call,
            max_retries=2,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
        )
        all_issues = list(det_issues)
        for issue in llm_review.issues:
            cleaned = issue.strip()
            if cleaned and cleaned not in all_issues:
                all_issues.append(cleaned)
        if not llm_review.passed and not llm_review.issues and not all_issues:
            all_issues.append("Groundedness check failed.")

        if not all_issues:
            lead.status = LeadStatus.DRAFTED
            lead.critique_issues = []
            lead.critique_notes = None
            return {"lead": lead}

        lead.critique_issues = all_issues
        lead.critique_notes = "; ".join(all_issues)
        if lead.revision_count < settings.MAX_REVISIONS:
            lead.revision_count += 1
            lead.status = LeadStatus.PROFILE_READY
        else:
            lead.status = LeadStatus.NEEDS_ATTENTION
    except Exception as exc:
        lead.status = LeadStatus.FAILED
        lead.error = f"critique failed: {format_exception_detail(exc)}"

    return {"lead": lead}
