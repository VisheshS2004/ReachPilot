"""Do-not-contact list management endpoints (/api/v1/do-not-contact)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user_id
from app.models.do_not_contact import DoNotContact
from app.schemas.safety import DoNotContactCreate, DoNotContactResponse
from app.services.safety import normalize_dnc_entry

router = APIRouter(prefix="/do-not-contact", tags=["safety"])


@router.get("", response_model=list[DoNotContactResponse])
async def list_do_not_contact(
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> list[DoNotContact]:
    """List all email addresses and domains blocked from receiving outreach."""
    res = await db.execute(
        select(DoNotContact)
        .where(DoNotContact.user_id == user_id)
        .order_by(DoNotContact.created_at.desc())
    )
    return list(res.scalars().all())


@router.post("", response_model=DoNotContactResponse, status_code=status.HTTP_201_CREATED)
async def add_do_not_contact(
    payload: DoNotContactCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> DoNotContact:
    """Add an email address or domain to the user's do-not-contact list."""
    try:
        entry_type, normalized_value = normalize_dnc_entry(
            payload.value,
            entry_type=payload.entry_type,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    existing = await db.execute(
        select(DoNotContact).where(
            DoNotContact.user_id == user_id,
            DoNotContact.entry_type == entry_type,
            DoNotContact.value == normalized_value,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"'{normalized_value}' is already on your do-not-contact list.",
        )

    entry = DoNotContact(
        user_id=user_id,
        entry_type=entry_type,
        value=normalized_value,
        reason=payload.reason.strip() if payload.reason and payload.reason.strip() else None,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_do_not_contact(
    entry_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> Response:
    """Remove an entry from the user's do-not-contact list."""
    res = await db.execute(
        select(DoNotContact).where(
            DoNotContact.id == entry_id,
            DoNotContact.user_id == user_id,
        )
    )
    entry = res.scalar_one_or_none()
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Do-not-contact entry not found.",
        )
    await db.delete(entry)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
