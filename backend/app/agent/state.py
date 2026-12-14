"""LangGraph state definitions, lead models, statuses, and merge reducers."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, TypedDict
from uuid import UUID

from pydantic import BaseModel, Field


class LeadStatus(StrEnum):
    """Lifecycle status of an individual outreach lead in the graph."""

    PENDING = "pending"
    INVALID_URL = "invalid_url"
    NEEDS_EMAIL = "needs_email"
    NEEDS_DETAILS = "needs_details"
    PROFILE_READY = "profile_ready"
    DRAFTED = "drafted"
    NEEDS_ATTENTION = "needs_attention"
    APPROVED = "approved"
    SKIPPED = "skipped"
    DRAFT_CREATED = "draft_created"
    SENT = "sent"
    SEND_FAILED = "send_failed"
    FAILED = "failed"


EmailStatus = Literal["verified", "risky", "user_provided", "not_found", "manual"]


class LeadInput(BaseModel):
    """Raw input row for a single recipient."""

    url: str
    name: str | None = None
    company: str | None = None
    title: str | None = None
    email: str | None = None
    notes: str | None = None


class ResumeInfo(BaseModel):
    """Resume record loaded from the database for agent selection and attachment."""

    id: UUID
    label: str
    candidate_name: str | None = None
    summary: str | None = None
    skills: list[str] | None = None
    domains: list[str] | None = None
    is_default: bool = False
    file_path: str | None = None
    text: str


class HookItem(BaseModel):
    """Grounded personalization hook backed by an exact substring of allowed_text."""

    hook: str
    evidence: str


class EmailDraft(BaseModel):
    """Structured outreach email subject and body."""

    subject: str
    body: str


class LeadProfile(BaseModel):
    """Grounded recipient profile built from user inputs, email lookup, and profile MCP."""

    name: str | None = None
    first_name: str | None = None
    title: str | None = None
    company: str | None = None
    company_domain: str | None = None
    location: str | None = None
    about: str | None = None
    notes: str | None = None
    allowed_text: str = ""


class Lead(BaseModel):
    """Full per-lead processing state including email, profile, draft, review, and send state."""

    lead_id: str
    input: LeadInput
    url: str
    email: str | None = None
    email_status: EmailStatus | None = None
    email_provider: str | None = None
    provider_trail: list[dict[str, Any]] = Field(default_factory=list)
    manual_lookup_url: str | None = None
    person: dict[str, Any] | None = None
    profile: LeadProfile = Field(default_factory=LeadProfile)
    status: LeadStatus = LeadStatus.PENDING
    skip_reason: str | None = None
    error: str | None = None

    # Part 4 fields
    selected_resume_id: str | None = None
    resume_reason: str | None = None
    resume_confidence: float | None = None
    runner_up_resume_id: str | None = None
    hooks: list[HookItem] = Field(default_factory=list)
    draft: EmailDraft | None = None
    critique_issues: list[str] = Field(default_factory=list)
    critique_notes: str | None = None
    revision_count: int = 0

    # Part 5 fields
    mail_draft_id: str | None = None
    sent_at: datetime | None = None


def merge_leads(
    existing: dict[str, Lead] | None,
    updates: dict[str, Lead] | None,
) -> dict[str, Lead]:
    """Reducer that merges lead updates by lead_id so later updates replace earlier ones."""
    merged = dict(existing or {})
    if updates:
        merged.update(updates)
    return merged


class AgentState(TypedDict, total=False):
    """Top-level LangGraph state shared across parallel lead branches."""

    run_id: str
    role: str
    job_description: str | None
    tone: str
    resume_mode: Literal["auto", "pinned"]
    pinned_resume_id: str | None
    send_mode: Literal["draft", "send"]
    resumes: list[ResumeInfo]
    lead_inputs: list[LeadInput]
    leads: Annotated[dict[str, Lead], merge_leads]


class LeadSubgraphState(TypedDict, total=False):
    """State passed to the per-lead processing subgraph."""

    lead: Lead
    role: str
    job_description: str | None
    tone: str
    resume_mode: Literal["auto", "pinned"]
    pinned_resume_id: str | None
    instruction: str | None
    resumes: list[ResumeInfo]
