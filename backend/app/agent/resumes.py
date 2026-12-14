"""Database helper loading a user's saved resumes into ResumeInfo objects."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.state import ResumeInfo
from app.models.resume import Resume


async def load_user_resumes(db: AsyncSession, user_id: UUID) -> list[ResumeInfo]:
    """Load all saved resumes for user_id from the database into ResumeInfo models."""
    result = await db.execute(
        select(Resume)
        .where(Resume.user_id == user_id)
        .order_by(Resume.is_default.desc(), Resume.created_at.desc())
    )
    resumes = result.scalars().all()
    return [
        ResumeInfo(
            id=r.id,
            label=r.label,
            candidate_name=r.candidate_name,
            summary=r.summary,
            skills=r.skills,
            domains=r.domains,
            is_default=r.is_default,
            file_path=r.file_path,
            text=r.raw_text,
        )
        for r in resumes
    ]
