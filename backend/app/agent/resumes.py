"""Database helper loading a user's saved resumes into ResumeInfo objects."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.agent.state import ResumeInfo
from app.models.resume import Resume
from app.services.storage import StorageBackend


async def load_user_resumes(db: AsyncSession, user_id: UUID) -> list[ResumeInfo]:
    """Load all saved resumes for user_id from the database into ResumeInfo models."""
    result = await db.execute(
        select(Resume)
        .options(defer(Resume.file_bytes))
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


async def ensure_resume_file_on_disk(
    db: AsyncSession,
    storage: StorageBackend,
    resume: ResumeInfo,
) -> None:
    """Restore a resume file from DB file_bytes onto local storage if disk was wiped."""
    if not resume.file_path:
        return
    if await storage.exists(resume.file_path):
        return
    res = await db.execute(select(Resume.file_bytes).where(Resume.id == resume.id))
    raw_bytes = res.scalar_one_or_none()
    if raw_bytes:
        await storage.save(resume.file_path, raw_bytes)
