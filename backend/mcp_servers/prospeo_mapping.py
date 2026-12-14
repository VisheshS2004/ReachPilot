"""Single-file official API response mapper for Prospeo (/enrich-person)."""

from typing import Any

from mcp_servers.email_mapping import (
    EmailLookupResult,
    EmailStatus,
    PersonInfo,
    normalize_confidence,
)


def _map_prospeo_status(raw_status: Any, email: str | None) -> EmailStatus:
    """Map Prospeo email_status values onto verified | risky | not_found."""
    if not email:
        return "not_found"
    text = str(raw_status or "").strip().upper()
    if text in {"VALID", "VERIFIED"}:
        return "verified"
    if text in {"CATCH_ALL", "ACCEPT_ALL", "UNKNOWN", "RISKY", "UNVERIFIED"}:
        return "risky"
    if text in {"INVALID", "NOT_FOUND", "UNDELIVERABLE"}:
        return "not_found"
    return "risky"


def _format_location(raw_location: Any) -> str | None:
    if isinstance(raw_location, str):
        return raw_location.strip() or None
    if not isinstance(raw_location, dict):
        return None
    parts = [
        str(raw_location[k]).strip()
        for k in ("city", "state", "country")
        if raw_location.get(k)
    ]
    return ", ".join(parts) if parts else None


def map_prospeo_response(payload: dict[str, Any]) -> EmailLookupResult:
    """Map Prospeo POST /enrich-person JSON payload into EmailLookupResult."""
    if payload.get("error") is True:
        return EmailLookupResult(
            email=None,
            status="not_found",
            confidence=None,
            provider="prospeo",
        )

    response = payload.get("response") or {}
    person_raw = response.get("person") if isinstance(response, dict) else {}
    company_raw = response.get("company") if isinstance(response, dict) else {}
    if not isinstance(person_raw, dict):
        person_raw = {}
    if not isinstance(company_raw, dict):
        company_raw = {}

    email = person_raw.get("email")
    status = _map_prospeo_status(person_raw.get("email_status"), email)

    full_name = person_raw.get("full_name")
    if not full_name and (person_raw.get("first_name") or person_raw.get("last_name")):
        full_name = " ".join(
            str(x).strip()
            for x in (person_raw.get("first_name"), person_raw.get("last_name"))
            if x
        )

    company_domain = company_raw.get("website")
    if isinstance(company_domain, str):
        company_domain = (
            company_domain.strip()
            .lower()
            .removeprefix("https://")
            .removeprefix("http://")
            .removeprefix("www.")
            .split("/")[0]
            or None
        )

    person = PersonInfo(
        full_name=full_name,
        title=person_raw.get("current_job_title") or person_raw.get("headline"),
        company=company_raw.get("name"),
        company_domain=company_domain,
        location=_format_location(person_raw.get("location")),
    )
    has_person = any(person.model_dump().values())

    if status == "not_found":
        return EmailLookupResult(
            email=None,
            status="not_found",
            confidence=None,
            provider="prospeo",
            person=person if has_person else None,
        )

    return EmailLookupResult(
        email=str(email),
        status=status,
        confidence=normalize_confidence(person_raw.get("confidence_score")),
        provider="prospeo",
        person=person if has_person else None,
    )
