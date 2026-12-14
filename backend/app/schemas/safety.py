"""Pydantic request and response schemas for do-not-contact management."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DoNotContactCreate(BaseModel):
    """Request body for adding an email or domain to do_not_contact."""

    value: str = Field(min_length=1, max_length=320)
    entry_type: Literal["email", "domain"] | None = None
    reason: str | None = Field(default=None, max_length=500)


class DoNotContactResponse(BaseModel):
    """Serialized DoNotContact suppression entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    entry_type: str
    value: str
    reason: str | None = None
    created_at: datetime
