"""Pydantic schemas for resume list, detail, and partial update payloads."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ResumeListItem(BaseModel):
    """Resume metadata returned in list views (excludes raw_text)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    label: str
    filename: str
    mime_type: str
    candidate_name: str | None = None
    summary: str | None
    skills: list[str] | None
    domains: list[str] | None = None
    is_default: bool
    created_at: datetime
    updated_at: datetime


class ResumeDetail(ResumeListItem):
    """Full resume details including extracted raw_text."""

    raw_text: str


class ResumeUpdate(BaseModel):
    """Fields allowed when updating a resume."""

    label: str | None = Field(default=None, min_length=1, max_length=100)
    is_default: bool | None = None
    raw_text: str | None = Field(default=None, min_length=1)

    @field_validator("label", "raw_text")
    @classmethod
    def strip_and_require_non_empty(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Value must not be empty or whitespace-only.")
        return stripped
