"""LLM-powered resume analysis service extracting candidate_name, summary, skills, and domains."""

import logging
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent import llm as llm_module
from app.agent.nodes.common import call_with_retries
from app.core.config import settings
from app.core.database import async_session_factory
from app.models.resume import Resume
from app.prompts import render_prompt

logger = logging.getLogger(__name__)


class ResumeAnalysisResult(BaseModel):
    """Structured LLM extraction from a single resume's raw text."""

    candidate_name: str | None = None
    summary: str
    skills: list[str] = Field(default_factory=list)
    domains: list[str] = Field(default_factory=list)
    seniority: str | None = None


def get_analysis_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the async session factory used by background resume analysis."""
    return async_session_factory


def _truncate_words(text: str, max_words: int = 80) -> str:
    words = text.split()
    if len(words) <= max_words:
        return " ".join(words)
    return " ".join(words[:max_words])


async def analyze_resume(
    resume_id: UUID,
    db: AsyncSession | None = None,
) -> Resume:
    """Analyze a resume with the configured LLM and persist structured metadata."""
    owns_session = db is None
    if owns_session:
        factory = get_analysis_session_factory()
        async with factory() as session:
            return await _analyze_with_session(resume_id, session)
    assert db is not None
    return await _analyze_with_session(resume_id, db)


async def _analyze_with_session(resume_id: UUID, db: AsyncSession) -> Resume:
    result = await db.execute(select(Resume).where(Resume.id == resume_id))
    resume = result.scalar_one_or_none()
    if resume is None:
        raise ValueError(f"Resume '{resume_id}' not found.")

    prompt = render_prompt("analyze_resume", resume_text=resume.raw_text)

    async def _call() -> ResumeAnalysisResult:
        model = llm_module.get_llm(temperature=0.0, max_tokens=settings.LLM_MAX_OUTPUT_TOKENS)
        structured = model.with_structured_output(ResumeAnalysisResult)
        parsed = await structured.ainvoke(prompt)
        return (
            parsed
            if isinstance(parsed, ResumeAnalysisResult)
            else ResumeAnalysisResult.model_validate(parsed)
        )

    analysis = await call_with_retries(
        _call,
        max_retries=2,
        timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
    )

    resume.candidate_name = analysis.candidate_name.strip() if analysis.candidate_name else None
    resume.summary = _truncate_words(analysis.summary.strip(), max_words=80)
    resume.skills = [s.strip() for s in analysis.skills if s.strip()]
    resume.domains = [d.strip() for d in analysis.domains if d.strip()]

    await db.commit()
    await db.refresh(resume)
    return resume


async def analyze_resume_background(resume_id: UUID) -> None:
    """Best-effort background analysis that never fails the parent upload or edit."""
    try:
        await analyze_resume(resume_id)
    except Exception as exc:
        logger.warning(
            "Background resume analysis failed for %s (%s): %s",
            resume_id,
            type(exc).__name__,
            exc,
        )
