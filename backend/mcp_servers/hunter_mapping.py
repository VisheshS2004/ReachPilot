"""Single-file official API response mapper for Hunter.io (GET /v2/email-finder)."""

from typing import Any

from mcp_servers.email_mapping import (
    EmailLookupResult,
    EmailStatus,
    PersonInfo,
    normalize_confidence,
)


def _map_hunter_status(
    verification_status: Any,
    accept_all: Any,
    email: str | None,
) -> EmailStatus:
    """Map Hunter verification.status and accept_all onto verified | risky | not_found."""
    if not email:
        return "not_found"
    text = str(verification_status or "").strip().lower()
    if text == "invalid" or text == "disposable":
        return "not_found"
    if accept_all is True or text in {"accept_all", "unknown", "webmail"}:
        return "risky"
    if text == "valid":
        return "verified"
    return "risky"


def map_hunter_response(payload: dict[str, Any]) -> EmailLookupResult:
    """Map Hunter GET /v2/email-finder JSON payload into EmailLookupResult."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return EmailLookupResult(
            email=None,
            status="not_found",
            confidence=None,
            provider="hunter",
        )

    email = data.get("email")
    verification = data.get("verification")
    verification_status = (
        verification.get("status") if isinstance(verification, dict) else None
    )
    status = _map_hunter_status(verification_status, data.get("accept_all"), email)

    full_name = None
    if data.get("first_name") or data.get("last_name"):
        full_name = " ".join(
            str(x).strip()
            for x in (data.get("first_name"), data.get("last_name"))
            if x
        )

    person = PersonInfo(
        full_name=full_name,
        title=data.get("position"),
        company=data.get("company"),
        company_domain=data.get("domain"),
        location=None,
    )
    has_person = any(person.model_dump().values())

    if status == "not_found":
        return EmailLookupResult(
            email=None,
            status="not_found",
            confidence=None,
            provider="hunter",
            person=person if has_person else None,
        )

    return EmailLookupResult(
        email=str(email),
        status=status,
        confidence=normalize_confidence(data.get("score")),
        provider="hunter",
        person=person if has_person else None,
    )
