"""SQLAlchemy ORM model persisting per-lead state, drafts, and send outcomes."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, DateTime, Float, ForeignKey, String, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class LeadRecord(Base):
    """Persisted lead state associated with an outreach Run."""

    __tablename__ = "leads"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("runs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    user_name: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)
    user_company: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)
    user_title: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)
    user_email: Mapped[str | None] = mapped_column(String(320), nullable=True, default=None)
    user_notes: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    profile: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, default=None)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True, default=None)
    email_status: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    email_provider: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    email_source: Mapped[str | None] = mapped_column(String(16), nullable=True, default=None)
    manual_lookup_url: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, default=None
    )
    person: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, default=None)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    skip_reason: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    selected_resume_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    resume_reason: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    resume_confidence: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    hooks: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    subject: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    body: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    critique_notes: Mapped[list[str] | None] = mapped_column(JSON, nullable=True, default=None)
    error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    mail_draft_id: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
        server_default=func.now(),
    )
