"""Database maintenance helpers for expired email cache cleanup and privacy retention."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.email_cache import EmailLookupCache
from app.models.lead import LeadRecord


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


async def purge_expired_email_cache(
    db: AsyncSession,
    *,
    dry_run: bool = False,
) -> int:
    """Delete expired email_lookup_cache rows and return the number removed."""
    now = datetime.now(UTC)
    res = await db.execute(select(EmailLookupCache))
    rows = list(res.scalars().all())
    expired = [row for row in rows if _as_utc(row.expires_at) <= now]

    if not dry_run and expired:
        for row in expired:
            await db.delete(row)
        await db.commit()
    return len(expired)


async def purge_old_profile_data(
    db: AsyncSession,
    *,
    retention_days: int | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Redact stored profile/notes/user fields and old cache entries past retention_days."""
    days = settings.PROFILE_RETENTION_DAYS if retention_days is None else retention_days
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=days)

    lead_res = await db.execute(select(LeadRecord))
    leads_redacted = 0
    for lead in lead_res.scalars().all():
        if _as_utc(lead.updated_at) >= cutoff:
            continue
        has_pii = any(
            val is not None
            for val in (
                lead.profile,
                lead.person,
                lead.user_notes,
                lead.user_name,
                lead.user_company,
                lead.user_title,
                lead.user_email,
            )
        )
        if not has_pii:
            continue
        leads_redacted += 1
        if not dry_run:
            lead.profile = None
            lead.person = None
            lead.user_notes = None
            lead.user_name = None
            lead.user_company = None
            lead.user_title = None
            lead.user_email = None

    cache_res = await db.execute(select(EmailLookupCache))
    cache_rows = [
        row
        for row in cache_res.scalars().all()
        if _as_utc(row.created_at) < cutoff or _as_utc(row.expires_at) <= now
    ]
    if not dry_run and cache_rows:
        for row in cache_rows:
            await db.delete(row)

    if not dry_run and (leads_redacted > 0 or cache_rows):
        await db.commit()

    return {"leads_redacted": leads_redacted, "cache_deleted": len(cache_rows)}
