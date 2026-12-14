"""Async SQLAlchemy persistence helpers for email lookup caching and monthly credit tracking."""

import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import async_session_factory  # noqa: E402
from app.models.email_cache import EmailLookupCache  # noqa: E402
from app.models.provider_usage import ProviderUsage  # noqa: E402
from mcp_servers.config import mcp_settings  # noqa: E402
from mcp_servers.email_mapping import (  # noqa: E402
    CreditUsageItem,
    EmailLookupResult,
    PersonInfo,
)


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the active async SQLAlchemy session factory (overridable in tests)."""
    return async_session_factory


def current_utc_month() -> str:
    """Return the current UTC month in YYYY-MM format."""
    return datetime.now(UTC).strftime("%Y-%m")


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


async def get_cached_lookup(
    session: AsyncSession,
    linkedin_url: str,
) -> EmailLookupResult | None:
    """Return a non-expired cached EmailLookupResult for linkedin_url, or None."""
    result = await session.execute(
        select(EmailLookupCache).where(EmailLookupCache.linkedin_url == linkedin_url)
    )
    row = result.scalar_one_or_none()
    if row is None:
        return None
    if _as_utc(row.expires_at) <= datetime.now(UTC):
        return None

    person = PersonInfo(**row.person) if isinstance(row.person, dict) else None
    return EmailLookupResult(
        email=row.email,
        status=row.status,  # type: ignore[arg-type]
        confidence=None,
        provider=row.provider,
        provider_trail=[],
        from_cache=True,
        person=person,
        manual_lookup_url=None,
    )


async def save_cached_lookup(
    session: AsyncSession,
    linkedin_url: str,
    result: EmailLookupResult,
    ttl_days: int,
) -> None:
    """Insert or update an email lookup cache entry with the given TTL in days."""
    now = datetime.now(UTC)
    expires_at = now + timedelta(days=ttl_days)
    person_dict: dict[str, Any] | None = (
        result.person.model_dump() if result.person is not None else None
    )

    existing_res = await session.execute(
        select(EmailLookupCache).where(EmailLookupCache.linkedin_url == linkedin_url)
    )
    row = existing_res.scalar_one_or_none()
    if row is None:
        row = EmailLookupCache(
            linkedin_url=linkedin_url,
            email=result.email,
            status=result.status,
            person=person_dict,
            provider=result.provider,
            created_at=now,
            expires_at=expires_at,
        )
        session.add(row)
    else:
        row.email = result.email
        row.status = result.status
        row.person = person_dict
        row.provider = result.provider
        row.created_at = now
        row.expires_at = expires_at

    await session.commit()


async def get_provider_credits_used(
    session: AsyncSession,
    provider: str,
    month: str,
) -> int:
    """Return credits_used for the given provider and YYYY-MM month."""
    result = await session.execute(
        select(ProviderUsage).where(
            ProviderUsage.provider == provider,
            ProviderUsage.month == month,
        )
    )
    row = result.scalar_one_or_none()
    return row.credits_used if row is not None else 0


async def record_provider_usage(
    session: AsyncSession,
    provider: str,
    month: str,
    hit: bool,
    credits_per_hit: int,
) -> None:
    """Increment lookup count, and increment hits + credits_used only when an email is found."""
    result = await session.execute(
        select(ProviderUsage).where(
            ProviderUsage.provider == provider,
            ProviderUsage.month == month,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        row = ProviderUsage(
            provider=provider,
            month=month,
            lookups=0,
            hits=0,
            credits_used=0,
            updated_at=datetime.now(UTC),
        )
        session.add(row)

    row.lookups += 1
    if hit:
        row.hits += 1
        row.credits_used += credits_per_hit
    row.updated_at = datetime.now(UTC)
    await session.commit()


async def list_credit_usage(
    session_factory_fn: Callable[[], async_sessionmaker[AsyncSession]] | None = None,
    month: str | None = None,
) -> list[CreditUsageItem]:
    """Return monthly credit usage summaries for capped and active providers."""
    target_month = month or current_utc_month()
    factory = (session_factory_fn or get_session_factory)()
    async with factory() as session:
        result = await session.execute(
            select(ProviderUsage).where(ProviderUsage.month == target_month)
        )
        rows = {row.provider: row for row in result.scalars().all()}

    ordered_providers: list[str] = ["prospeo", "hunter"]
    for name in mcp_settings.email_provider_chain:
        if name not in ordered_providers and name != "manual":
            ordered_providers.append(name)
    for name in rows:
        if name not in ordered_providers:
            ordered_providers.append(name)

    items: list[CreditUsageItem] = []
    for provider in ordered_providers:
        row = rows.get(provider)
        used = row.credits_used if row is not None else 0
        limit = mcp_settings.monthly_limit_for(provider)
        remaining = max(0, limit - used) if limit is not None else None
        items.append(
            CreditUsageItem(
                provider=provider,
                month=target_month,
                used=used,
                limit=limit,
                remaining=remaining,
            )
        )
    return items
