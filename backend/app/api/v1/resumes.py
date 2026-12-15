"""Resume CRUD, file download, default-promotion, and upload validation endpoints."""

from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user_id
from app.models.resume import Resume
from app.schemas.resume import ResumeDetail, ResumeListItem, ResumeUpdate
from app.services.extraction import ALLOWED_EXTENSIONS, TextExtractionError, extract_resume_text
from app.services.resume_analysis import analyze_resume, analyze_resume_background
from app.services.storage import StorageBackend, get_storage

router = APIRouter(prefix="/resumes", tags=["resumes"])


async def _get_user_resume_or_404(
    db: AsyncSession,
    resume_id: UUID,
    user_id: UUID,
    *,
    include_file_bytes: bool = False,
) -> Resume:
    stmt = select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
    if not include_file_bytes:
        stmt = stmt.options(defer(Resume.file_bytes))
    result = await db.execute(stmt)
    resume = result.scalar_one_or_none()
    if resume is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
    return resume


@router.post("", response_model=ResumeDetail, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    background_tasks: BackgroundTasks,
    file: Annotated[UploadFile, File(...)],
    label: Annotated[str, Form(...)],
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
    storage: Annotated[StorageBackend, Depends(get_storage)],
) -> Resume:
    """Upload a PDF or DOCX resume, extract text, and persist metadata."""
    clean_label = label.strip()
    if not clean_label or len(clean_label) > 100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Label must be between 1 and 100 characters.",
        )

    raw_name = file.filename or ""
    if "\x00" in raw_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid filename.",
        )

    safe_filename = Path(raw_name).name
    ext = Path(safe_filename).suffix.lower()
    expected_mime = ALLOWED_EXTENSIONS.get(ext)
    if expected_mime is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only .pdf and .docx files are supported.",
        )

    if file.content_type and file.content_type not in {expected_mime, "application/octet-stream"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported content type '{file.content_type}' for {ext} file.",
        )

    count_result = await db.execute(
        select(func.count(Resume.id)).where(Resume.user_id == user_id)
    )
    existing_count = count_result.scalar_one()
    if existing_count >= settings.MAX_RESUMES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum of {settings.MAX_RESUMES} resumes reached.",
        )

    dup_result = await db.execute(
        select(Resume.id).where(Resume.user_id == user_id, Resume.label == clean_label)
    )
    if dup_result.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A resume with label '{clean_label}' already exists.",
        )

    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_MB} MB.",
        )

    if ext == ".pdf" and not data.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file signature does not match PDF format.",
        )
    if ext == ".docx" and not data.startswith(b"PK\x03\x04"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file signature does not match DOCX format.",
        )

    try:
        raw_text = await extract_resume_text(data, ext)
    except TextExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    resume_id = uuid4()
    storage_key = f"{user_id}/{resume_id}{ext}"
    stored_key = await storage.save(storage_key, data)

    resume = Resume(
        id=resume_id,
        user_id=user_id,
        label=clean_label,
        filename=safe_filename,
        file_path=stored_key,
        file_bytes=data,
        mime_type=expected_mime,
        raw_text=raw_text,
        is_default=(existing_count == 0),
    )
    db.add(resume)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        await storage.delete(stored_key)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A resume with label '{clean_label}' already exists.",
        ) from exc
    except Exception:
        await db.rollback()
        await storage.delete(stored_key)
        raise

    await db.refresh(resume)
    background_tasks.add_task(analyze_resume_background, resume.id)
    return resume


@router.get("", response_model=list[ResumeListItem])
async def list_resumes(
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> list[Resume]:
    """List all resumes for the current user without raw_text."""
    result = await db.execute(
        select(Resume)
        .options(defer(Resume.raw_text), defer(Resume.file_bytes))
        .where(Resume.user_id == user_id)
        .order_by(Resume.is_default.desc(), Resume.created_at.desc())
    )
    return list(result.scalars().all())


@router.get("/{resume_id}", response_model=ResumeDetail)
async def get_resume(
    resume_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> Resume:
    """Get full details for a single resume including raw_text."""
    return await _get_user_resume_or_404(db, resume_id, user_id)


@router.patch("/{resume_id}", response_model=ResumeDetail)
async def update_resume(
    resume_id: UUID,
    payload: ResumeUpdate,
    background_tasks: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> Resume:
    """Update a resume's label, default status, or extracted raw_text."""
    resume = await _get_user_resume_or_404(db, resume_id, user_id)
    raw_text_edited = payload.raw_text is not None and payload.raw_text != resume.raw_text

    if payload.label is not None and payload.label != resume.label:
        dup_result = await db.execute(
            select(Resume.id).where(
                Resume.user_id == user_id,
                Resume.label == payload.label,
                Resume.id != resume.id,
            )
        )
        if dup_result.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A resume with label '{payload.label}' already exists.",
            )
        resume.label = payload.label

    if payload.raw_text is not None:
        resume.raw_text = payload.raw_text

    if payload.is_default is True and not resume.is_default:
        await db.execute(
            update(Resume)
            .where(Resume.user_id == user_id, Resume.id != resume.id)
            .values(is_default=False)
        )
        resume.is_default = True
    elif payload.is_default is False and resume.is_default:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Cannot unset the default resume directly; "
                "set another resume as default instead."
            ),
        )

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A resume with label '{payload.label}' already exists.",
        ) from exc

    await db.refresh(resume)
    if raw_text_edited:
        background_tasks.add_task(analyze_resume_background, resume.id)
    return resume


@router.post("/{resume_id}/analyze", response_model=ResumeDetail)
async def analyze_resume_endpoint(
    resume_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> Resume:
    """Analyze the resume with the configured LLM and store summary, skills, and domains."""
    await _get_user_resume_or_404(db, resume_id, user_id)
    try:
        return await analyze_resume(resume_id, db=db)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Resume analysis failed: {type(exc).__name__}: {exc}",
        ) from exc


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resume(
    resume_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
    storage: Annotated[StorageBackend, Depends(get_storage)],
) -> Response:
    """Delete a resume and its stored file, promoting another default if needed."""
    resume = await _get_user_resume_or_404(db, resume_id, user_id)
    was_default = resume.is_default
    storage_key = resume.file_path

    await db.delete(resume)
    if was_default:
        await db.flush()
        next_result = await db.execute(
            select(Resume)
            .where(Resume.user_id == user_id)
            .order_by(Resume.created_at.desc())
            .limit(1)
        )
        next_default = next_result.scalar_one_or_none()
        if next_default is not None:
            next_default.is_default = True

    await db.commit()
    await storage.delete(storage_key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{resume_id}/file")
async def download_resume_file(
    resume_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
    storage: Annotated[StorageBackend, Depends(get_storage)],
) -> Response:
    """Download the original uploaded resume file."""
    resume = await _get_user_resume_or_404(db, resume_id, user_id, include_file_bytes=True)
    try:
        data = await storage.read(resume.file_path)
    except FileNotFoundError as exc:
        if resume.file_bytes is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Stored resume file not found.",
            ) from exc
        data = resume.file_bytes
        await storage.save(resume.file_path, data)

    safe_name = resume.filename.replace('"', "")
    return Response(
        content=data,
        media_type=resume.mime_type,
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )
