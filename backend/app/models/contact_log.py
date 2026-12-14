"""SQLAlchemy ORM model recording created drafts and sent emails for cooldown and daily caps."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ContactLog(Base):
    """Audit log of approved outreach actions (draft_created or sent) per recipient."""

    __tablename__ = "contact_log"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(320), index=True, nullable=False)
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, default=None)
    lead_id: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=False,
        default=_utc_now,
        server_default=func.now(),
    )
