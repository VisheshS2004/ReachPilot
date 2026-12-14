"""SQLAlchemy ORM model tracking monthly email-provider lookups, hits, and credits."""

from datetime import UTC, datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ProviderUsage(Base):
    """Monthly per-provider lookup and credit usage counter."""

    __tablename__ = "provider_usage"

    provider: Mapped[str] = mapped_column(String(64), primary_key=True, nullable=False)
    month: Mapped[str] = mapped_column(String(7), primary_key=True, nullable=False)
    lookups: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    hits: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    credits_used: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
        server_default=func.now(),
    )
