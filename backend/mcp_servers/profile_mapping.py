"""Single-file HTTP response field mapping for the Profile Enrichment API provider."""

from typing import Any

from pydantic import BaseModel, Field


class ProfileResult(BaseModel):
    """Structured LinkedIn profile data returned by get_profile."""

    found: bool
    name: str | None = None
    headline: str | None = None
    title: str | None = None
    company: str | None = None
    company_domain: str | None = None
    location: str | None = None
    about: str | None = None
    recent_posts: list[str] = Field(default_factory=list)
    source: str
    reason: str | None = None


def map_profile_response(payload: dict[str, Any], source: str = "http") -> ProfileResult:
    """Map a third-party enrichment API JSON payload into ProfileResult.

    Replace or adjust the field keys below if your enrichment provider uses
    different property names.
    """
    person = payload.get("person", payload)
    if not person or payload.get("found") is False:
        return ProfileResult(
            found=False,
            source=source,
            reason=str(payload.get("reason") or "Profile not found."),
        )

    raw_posts = person.get("recent_posts") or person.get("posts") or []
    posts = [
        p.get("text", "") if isinstance(p, dict) else str(p)
        for p in raw_posts
        if p
    ]
    experiences = person.get("experiences") or []
    first_exp = experiences[0] if experiences and isinstance(experiences[0], dict) else {}

    return ProfileResult(
        found=True,
        name=person.get("name") or person.get("full_name"),
        headline=person.get("headline"),
        title=person.get("title") or person.get("job_title") or first_exp.get("title"),
        company=person.get("company") or person.get("company_name") or first_exp.get("company"),
        company_domain=person.get("company_domain") or first_exp.get("company_domain"),
        location=person.get("location") or person.get("city"),
        about=person.get("about") or person.get("summary"),
        recent_posts=[p for p in posts if p],
        source=source,
        reason=None,
    )
