"""Profile enrichment provider interface with manual (default), mock, and HTTP providers."""

from abc import ABC, abstractmethod
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, field_validator

from mcp_servers.config import mcp_settings
from mcp_servers.profile_mapping import ProfileResult, map_profile_response


def normalize_linkedin_url(raw_url: str) -> str:
    """Validate and normalize a linkedin.com/in/... profile URL."""
    candidate = raw_url.strip()
    if not candidate:
        raise ValueError("LinkedIn URL must not be empty.")
    if "://" not in candidate:
        candidate = f"https://{candidate}"

    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("LinkedIn URL must use http or https.")

    host = parsed.netloc.lower()
    if host not in {"linkedin.com", "www.linkedin.com"} and not host.endswith(".linkedin.com"):
        raise ValueError("Only linkedin.com/in/... profile URLs are accepted.")

    parts = [segment for segment in parsed.path.split("/") if segment]
    if len(parts) < 2 or parts[0].lower() != "in" or not parts[1]:
        raise ValueError("LinkedIn URL must point to a /in/<profile> path.")

    slug = parts[1].lower()
    return f"https://www.linkedin.com/in/{slug}"


def extract_linkedin_handle(normalized_url: str) -> str:
    """Extract the profile slug/handle from a normalized LinkedIn /in/ URL."""
    return normalized_url.rstrip("/").rsplit("/", 1)[-1].lower()


class GetProfileInput(BaseModel):
    """Validated input model for get_profile."""

    linkedin_url: str

    @field_validator("linkedin_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return normalize_linkedin_url(value)


class ProfileProvider(ABC):
    """Abstract interface for fetching LinkedIn profile data."""

    @abstractmethod
    async def get_profile(self, linkedin_url: str) -> ProfileResult:
        """Fetch profile details for a normalized LinkedIn /in/ URL."""


class ManualProfileProvider(ProfileProvider):
    """Default manual profile provider returning found=false without external calls."""

    async def get_profile(self, linkedin_url: str) -> ProfileResult:
        return ProfileResult(
            found=False,
            source="manual",
            reason="no profile provider configured; use user-entered details",
        )


_MOCK_PROFILES: dict[str, dict[str, object]] = {
    "jane-doe": {
        "name": "Jane Doe",
        "headline": "VP of Engineering at Acme Cloud | Distributed Systems",
        "title": "VP of Engineering",
        "company": "Acme Cloud",
        "company_domain": "acmecloud.io",
        "location": "San Francisco, CA",
        "about": "Scaling backend infrastructure and platform engineering teams.",
        "recent_posts": [
            "Hiring staff backend engineers for our data plane team.",
            "Lessons learned migrating 40+ microservices to async Python.",
        ],
    },
    "alex-rivera": {
        "name": "Alex Rivera",
        "headline": "Staff ML Engineer at VectorWorks",
        "title": "Staff ML Engineer",
        "company": "VectorWorks",
        "company_domain": "vectorworks.ai",
        "location": "New York, NY",
        "about": "Building retrieval pipelines and production agent evaluations.",
        "recent_posts": [
            "Evaluating tool-calling accuracy in multi-step agents.",
        ],
    },
}


class MockProfileProvider(ProfileProvider):
    """Deterministic in-memory profile provider used for local testing."""

    async def get_profile(self, linkedin_url: str) -> ProfileResult:
        slug = extract_linkedin_handle(linkedin_url)
        if "not-found" in slug or "missing" in slug or slug == "404":
            return ProfileResult(
                found=False,
                source="mock",
                reason=f"Profile '{slug}' not found.",
            )

        preset = _MOCK_PROFILES.get(slug)
        if preset is not None:
            return ProfileResult(
                found=True,
                name=str(preset["name"]),
                headline=str(preset["headline"]),
                title=str(preset["title"]),
                company=str(preset["company"]),
                company_domain=str(preset["company_domain"]),
                location=str(preset["location"]),
                about=str(preset["about"]),
                recent_posts=list(preset["recent_posts"]),  # type: ignore[arg-type]
                source="mock",
                reason=None,
            )

        parts = [part.capitalize() for part in slug.split("-") if part]
        display_name = " ".join(parts) or "Alex Smith"
        company_slug = f"{slug.split('-')[0]}labs"
        return ProfileResult(
            found=True,
            name=display_name,
            headline=f"Engineering Manager at {company_slug.capitalize()}",
            title="Engineering Manager",
            company=company_slug.capitalize(),
            company_domain=f"{company_slug}.com",
            location="Austin, TX",
            about=f"{display_name} leads product engineering initiatives.",
            recent_posts=[f"Sharing updates from {company_slug.capitalize()} engineering."],
            source="mock",
            reason=None,
        )


class HttpProfileProvider(ProfileProvider):
    """HTTP client calling a licensed profile enrichment API (never scrapes LinkedIn)."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 12.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not base_url or not api_key:
            raise ValueError(
                "PROFILE_API_BASE_URL and PROFILE_API_KEY must be set when PROFILE_PROVIDER=http."
            )
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def get_profile(self, linkedin_url: str) -> ProfileResult:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self.transport,
        ) as client:
            response = await client.get(
                self.base_url,
                params={"linkedin_url": linkedin_url},
                headers=headers,
            )

        if response.status_code == 404:
            return ProfileResult(
                found=False,
                source="http",
                reason="Profile not found by enrichment provider.",
            )
        if response.status_code >= 400:
            return ProfileResult(
                found=False,
                source="http",
                reason=f"Enrichment API returned HTTP {response.status_code}.",
            )

        return map_profile_response(response.json(), source="http")


def get_profile_provider() -> ProfileProvider:
    """Instantiate the configured ProfileProvider from environment settings."""
    if mcp_settings.PROFILE_PROVIDER == "http":
        return HttpProfileProvider(
            base_url=mcp_settings.PROFILE_API_BASE_URL,
            api_key=mcp_settings.PROFILE_API_KEY,
            timeout_seconds=mcp_settings.HTTP_TIMEOUT_SECONDS,
        )
    if mcp_settings.PROFILE_PROVIDER == "mock":
        return MockProfileProvider()
    return ManualProfileProvider()
