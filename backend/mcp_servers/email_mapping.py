"""Shared Email MCP response schemas and generic HTTP provider field mapping."""

from typing import Any, Literal

from pydantic import BaseModel, Field

EmailStatus = Literal["verified", "risky", "not_found", "manual"]
TrailOutcome = Literal["found", "not_found", "limit_reached", "error", "skipped"]


class PersonInfo(BaseModel):
    """Structured person metadata returned alongside an email lookup."""

    full_name: str | None = None
    title: str | None = None
    company: str | None = None
    company_domain: str | None = None
    location: str | None = None


class ProviderTrailItem(BaseModel):
    """Single provider attempt outcome recorded during an email lookup chain."""

    provider: str
    outcome: TrailOutcome


class EmailLookupResult(BaseModel):
    """Full structured output returned by the Email MCP find_email tool."""

    email: str | None = None
    status: EmailStatus
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    provider: str
    provider_trail: list[ProviderTrailItem] = Field(default_factory=list)
    from_cache: bool = False
    person: PersonInfo | None = None
    manual_lookup_url: str | None = None


class CreditUsageItem(BaseModel):
    """Monthly credit usage summary for a single email provider."""

    provider: str
    month: str
    used: int
    limit: int | None = None
    remaining: int | None = None


def normalize_confidence(raw_value: Any) -> float | None:
    """Normalize provider confidence values (0-100 or 0.0-1.0) to 0.0-1.0."""
    if raw_value is None:
        return None
    try:
        score = float(raw_value)
    except (TypeError, ValueError):
        return None
    if score > 1.0:
        score = score / 100.0
    return max(0.0, min(1.0, round(score, 4)))


def _normalize_generic_status(raw_status: Any, email: str | None) -> EmailStatus:
    """Map generic provider verification states onto verified | risky | not_found."""
    if not email:
        return "not_found"
    if isinstance(raw_status, bool):
        return "verified" if raw_status else "risky"
    text = str(raw_status or "").strip().lower()
    if text in {"verified", "valid", "deliverable", "ok"}:
        return "verified"
    if text in {"not_found", "missing", "none", "invalid", "undeliverable"}:
        return "not_found"
    return "risky"


def map_email_response(payload: dict[str, Any], provider: str = "http") -> EmailLookupResult:
    """Map a generic email-finder JSON response into EmailLookupResult."""
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        return EmailLookupResult(
            email=None,
            status="not_found",
            confidence=None,
            provider=provider,
        )

    email = data.get("email") or data.get("email_address")
    raw_status = data.get("status") or data.get("verification_status") or data.get("verified")
    status = _normalize_generic_status(raw_status, email)
    if status == "not_found":
        return EmailLookupResult(
            email=None,
            status="not_found",
            confidence=None,
            provider=provider,
        )

    raw_confidence = data.get("confidence") or data.get("score")
    if raw_confidence is None:
        raw_confidence = 0.9 if status == "verified" else 0.5
    confidence = normalize_confidence(raw_confidence)
    person = PersonInfo(
        full_name=data.get("full_name") or data.get("name"),
        title=data.get("title") or data.get("position"),
        company=data.get("company"),
        company_domain=data.get("company_domain") or data.get("domain"),
        location=data.get("location"),
    )
    if not any(person.model_dump().values()):
        person = None
    return EmailLookupResult(
        email=str(email),
        status=status,
        confidence=confidence,
        provider=provider,
        person=person,
    )
