"""Sending safety checks: do-not-contact suppression, contact cooldown, and daily quotas."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlparse
from uuid import UUID

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.contact_log import ContactLog
from app.models.do_not_contact import DoNotContact


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def normalize_dnc_entry(
    raw_value: str,
    entry_type: Literal["email", "domain"] | None = None,
) -> tuple[Literal["email", "domain"], str]:
    """Normalize and validate a do-not-contact email address or domain."""
    cleaned = raw_value.strip().lower()
    if not cleaned:
        raise ValueError("Do-not-contact value cannot be empty.")

    inferred_type = entry_type
    if inferred_type is None:
        inferred_type = "email" if "@" in cleaned and not cleaned.startswith("@") else "domain"

    if inferred_type == "email":
        try:
            validated = validate_email(cleaned, check_deliverability=False)
        except EmailNotValidError as exc:
            raise ValueError(f"Invalid email address: {exc}") from exc
        return "email", validated.normalized.lower()

    if "://" in cleaned:
        parsed = urlparse(cleaned)
        cleaned = (parsed.netloc or parsed.path).strip().lower()
    cleaned = cleaned.lstrip("@").split("/", 1)[0].strip()
    if not cleaned or "." not in cleaned or any(ch.isspace() for ch in cleaned):
        raise ValueError("Invalid domain name (expected e.g. 'company.com').")
    return "domain", cleaned


async def check_do_not_contact(
    db: AsyncSession,
    user_id: UUID,
    email: str,
) -> str | None:
    """Return a block reason if email or its domain is in do_not_contact, else None."""
    normalized_email = email.strip().lower()
    domain = normalized_email.rsplit("@", 1)[-1] if "@" in normalized_email else ""
    conditions = [
        (DoNotContact.entry_type == "email") & (DoNotContact.value == normalized_email),
    ]
    if domain:
        conditions.append(
            (DoNotContact.entry_type == "domain") & (DoNotContact.value == domain)
        )

    stmt = (
        select(DoNotContact)
        .where(DoNotContact.user_id == user_id, or_(*conditions))
        .limit(1)
    )
    res = await db.execute(stmt)
    match = res.scalar_one_or_none()
    if match is None:
        return None
    suffix = f" ({match.reason})" if match.reason else ""
    return f"Blocked by do-not-contact list ({match.entry_type}: {match.value}){suffix}."


async def check_contact_cooldown(
    db: AsyncSession,
    user_id: UUID,
    email: str,
    cooldown_days: int | None = None,
) -> str | None:
    """Return a skip reason if recipient was already contacted within cooldown_days, else None."""
    days = settings.CONTACT_COOLDOWN_DAYS if cooldown_days is None else cooldown_days
    if days <= 0:
        return None

    normalized_email = email.strip().lower()
    stmt = (
        select(ContactLog)
        .where(ContactLog.user_id == user_id, ContactLog.email == normalized_email)
        .order_by(ContactLog.created_at.desc())
        .limit(1)
    )
    res = await db.execute(stmt)
    latest = res.scalar_one_or_none()
    if latest is None:
        return None

    now = datetime.now(UTC)
    cutoff = now - timedelta(days=days)
    last_contacted = _as_utc(latest.created_at)
    if last_contacted >= cutoff:
        unlock_date = (last_contacted + timedelta(days=days)).date().isoformat()
        return (
            f"Skipped: already contacted within the last {days} days "
            f"(cooldown until {unlock_date})."
        )
    return None


async def count_emails_today(db: AsyncSession, user_id: UUID) -> int:
    """Count approved outreach emails (drafts created or sent) today in UTC."""
    now = datetime.now(UTC)
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    stmt = select(ContactLog.created_at).where(
        ContactLog.user_id == user_id,
        ContactLog.created_at >= start_of_day - timedelta(days=1),
    )
    res = await db.execute(stmt)
    return sum(1 for (ts,) in res.all() if _as_utc(ts) >= start_of_day)


async def get_daily_quota_status(db: AsyncSession, user_id: UUID) -> dict[str, int]:
    """Return today's email quota stats (limit, used, remaining)."""
    limit = max(0, settings.MAX_EMAILS_PER_DAY)
    used = await count_emails_today(db, user_id)
    return {
        "limit": limit,
        "used": used,
        "remaining": max(0, limit - used),
    }


async def check_daily_limit(
    db: AsyncSession,
    user_id: UUID,
    max_per_day: int | None = None,
) -> str | None:
    """Return a block reason if today's MAX_EMAILS_PER_DAY quota is exhausted, else None."""
    limit = settings.MAX_EMAILS_PER_DAY if max_per_day is None else max_per_day
    used = await count_emails_today(db, user_id)
    if used >= limit:
        return f"Daily email limit reached ({used}/{limit} approved emails today)."
    return None


async def record_contact_log(
    db: AsyncSession,
    user_id: UUID,
    email: str,
    action: Literal["draft_created", "sent"],
    run_id: UUID | None = None,
    lead_id: str | None = None,
) -> ContactLog:
    """Record a draft creation or send in contact_log."""
    normalized_email = email.strip().lower()
    domain = normalized_email.rsplit("@", 1)[-1] if "@" in normalized_email else None
    row = ContactLog(
        user_id=user_id,
        email=normalized_email,
        domain=domain,
        run_id=run_id,
        lead_id=lead_id,
        action=action,
        created_at=datetime.now(UTC),
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row
