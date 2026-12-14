"""Pydantic request and response schemas for runs, leads, review, regeneration, and config."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LeadInputSchema(BaseModel):
    """Single lead input payload accepted by POST /runs."""

    url: str
    name: str | None = None
    company: str | None = None
    title: str | None = None
    email: str | None = None
    notes: str | None = None


class RunCreate(BaseModel):
    """Request body for starting a new outreach run."""

    leads: list[LeadInputSchema] = Field(default_factory=list)
    urls: list[str] = Field(default_factory=list)
    role: str = Field(min_length=1, max_length=200)
    job_description: str | None = None
    tone: str = "professional"
    resume_mode: Literal["auto", "pinned"] = "auto"
    pinned_resume_id: UUID | None = None
    send_mode: Literal["draft", "send"] = "draft"

    @model_validator(mode="after")
    def combine_urls_and_leads(self) -> "RunCreate":
        if self.urls and not self.leads:
            self.leads = [LeadInputSchema(url=u) for u in self.urls]
        elif self.urls and self.leads:
            self.leads = [*self.leads, *(LeadInputSchema(url=u) for u in self.urls)]
        if not self.leads:
            raise ValueError("Provide at least one lead in 'leads' or 'urls'.")
        return self


class RunCreatedResponse(BaseModel):
    """202 Accepted response returning the created run_id."""

    run_id: UUID


class LeadResponse(BaseModel):
    """Serialized LeadRecord returned in run detail and lead action responses."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: UUID
    url: str
    user_name: str | None = None
    user_company: str | None = None
    user_title: str | None = None
    user_email: str | None = None
    user_notes: str | None = None
    profile: dict[str, Any] | None = None
    email: str | None = None
    email_status: str | None = None
    email_provider: str | None = None
    email_source: str | None = None
    manual_lookup_url: str | None = None
    person: dict[str, Any] | None = None
    status: str
    skip_reason: str | None = None
    selected_resume_id: str | None = None
    resume_reason: str | None = None
    resume_confidence: float | None = None
    hooks: list[dict[str, Any]] | None = None
    subject: str | None = None
    body: str | None = None
    critique_notes: list[str] | None = None
    error: str | None = None
    mail_draft_id: str | None = None
    sent_at: datetime | None = None
    updated_at: datetime


class RunSummaryResponse(BaseModel):
    """Summary metadata for a single Run."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    role: str
    job_description: str | None = None
    tone: str
    resume_mode: str
    pinned_resume_id: UUID | None = None
    status: str
    send_mode: str
    created_at: datetime
    completed_at: datetime | None = None


class RunDetailResponse(RunSummaryResponse):
    """Run metadata along with all associated lead records."""

    leads: list[LeadResponse] = Field(default_factory=list)


class ReviewDecisionSchema(BaseModel):
    """Reviewer decision for a single drafted or needs_attention lead."""

    lead_id: str
    action: Literal["approve", "skip"]
    subject: str | None = None
    body: str | None = None
    resume_id: str | None = None
    acknowledge_risky: bool = False


class ReviewRequest(BaseModel):
    """Request body for POST /runs/{id}/review."""

    decisions: list[ReviewDecisionSchema]
    send_mode: Literal["draft", "send"] | None = None


class RegenerateRequest(BaseModel):
    """Request body for POST /runs/{id}/leads/{lead_id}/regenerate."""

    instruction: str | None = None
    resume_id: str | None = None


class LeadEmailUpdateRequest(BaseModel):
    """Request body for POST /runs/{id}/leads/{lead_id}/email."""

    email: str | None = None
    name: str | None = None
    company: str | None = None
    title: str | None = None
    notes: str | None = None


class LateApproveRequest(BaseModel):
    """Request body for POST /runs/{id}/leads/{lead_id}/approve."""

    subject: str | None = None
    body: str | None = None
    resume_id: str | None = None
    acknowledge_risky: bool = False
    send_mode: Literal["draft", "send"] | None = None


class ConfigResponse(BaseModel):
    """Public runtime feature flags and daily quota exposed by GET /api/v1/config."""

    allow_send: bool
    allow_risky_emails: bool
    max_emails_per_day: int = 10
    emails_used_today: int = 0
    emails_remaining_today: int = 10
    contact_cooldown_days: int = 30
