"""Email provider chain (mock, prospeo, hunter, http, manual) with cache and credit limits."""

import asyncio
import logging
from abc import ABC, abstractmethod
from collections.abc import Callable
from urllib.parse import quote

import httpx
from pydantic import BaseModel, field_validator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mcp_servers import email_store
from mcp_servers.config import mcp_settings
from mcp_servers.email_mapping import (
    EmailLookupResult,
    PersonInfo,
    ProviderTrailItem,
    map_email_response,
)
from mcp_servers.email_store import (
    current_utc_month,
    get_cached_lookup,
    get_provider_credits_used,
    record_provider_usage,
    save_cached_lookup,
)
from mcp_servers.hunter_mapping import map_hunter_response
from mcp_servers.profile_provider import extract_linkedin_handle, normalize_linkedin_url
from mcp_servers.prospeo_mapping import map_prospeo_response

logger = logging.getLogger(__name__)

MAILMETEOR_BASE_URL = "https://mailmeteor.com/tools/linkedin-email-finder?linkedin-url="


def build_manual_lookup_url(normalized_linkedin_url: str) -> str:
    """Build a browser-only Mailmeteor lookup link without making any network call."""
    return f"{MAILMETEOR_BASE_URL}{quote(normalized_linkedin_url, safe='')}"


class FindEmailInput(BaseModel):
    """Validated input parameters for find_email."""

    linkedin_url: str
    first_name: str | None = None
    last_name: str | None = None
    company_domain: str | None = None

    @field_validator("linkedin_url")
    @classmethod
    def validate_linkedin(cls, value: str) -> str:
        return normalize_linkedin_url(value)

    @field_validator("first_name", "last_name")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("company_domain")
    @classmethod
    def normalize_domain(cls, value: str | None) -> str | None:
        if value is None:
            return None
        domain = value.strip().lower().removeprefix("https://").removeprefix("http://")
        domain = domain.removeprefix("www.").split("/")[0]
        if not domain:
            return None
        if "." not in domain:
            raise ValueError("company_domain must be a valid domain (e.g. acme.com).")
        return domain


class EmailProvider(ABC):
    """Abstract interface for locating and verifying a contact's work email."""

    name: str

    @abstractmethod
    async def find_email(self, params: FindEmailInput) -> EmailLookupResult:
        """Look up a work email for the given contact details."""


class MockEmailProvider(EmailProvider):
    """Deterministic mock email finder returning verified, risky, or not_found."""

    name = "mock"

    async def find_email(self, params: FindEmailInput) -> EmailLookupResult:
        handle = extract_linkedin_handle(params.linkedin_url)
        parts = [p for p in handle.split("-") if p]
        first = (params.first_name or (parts[0] if parts else "alex")).lower()
        last = (params.last_name or (parts[1] if len(parts) > 1 else "smith")).lower()
        domain = params.company_domain or f"{first}labs.io"
        full_name = f"{first.capitalize()} {last.capitalize()}"
        person = PersonInfo(
            full_name=full_name,
            title="Engineering Lead",
            company=domain.split(".")[0].capitalize(),
            company_domain=domain,
            location="San Francisco, CA",
        )

        if "notfound" in handle or "not-found" in handle or "unknown" in handle or (
            params.company_domain and "notfound" in params.company_domain
        ):
            return EmailLookupResult(
                email=None,
                status="not_found",
                confidence=None,
                provider="mock",
                person=None,
            )

        domain_text = params.company_domain or ""
        if (
            "risky" in handle
            or "unverified" in handle
            or "risky" in domain_text
            or "unverified" in domain_text
        ):
            return EmailLookupResult(
                email=f"{first}.{last}@{domain}",
                status="risky",
                confidence=0.55,
                provider="mock",
                person=person,
            )

        return EmailLookupResult(
            email=f"{first}.{last}@{domain}",
            status="verified",
            confidence=0.95,
            provider="mock",
            person=person,
        )


class ManualEmailProvider(EmailProvider):
    """Non-network fallback returning a browser-only Mailmeteor lookup link."""

    name = "manual"

    async def find_email(self, params: FindEmailInput) -> EmailLookupResult:
        return EmailLookupResult(
            email=None,
            status="manual",
            confidence=None,
            provider="manual",
            manual_lookup_url=build_manual_lookup_url(params.linkedin_url),
        )


async def _request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    max_retries: int,
    backoff_base_seconds: float,
    **kwargs: object,
) -> httpx.Response:
    """Execute an HTTP request with up to 2 retries on 429 or 5xx responses."""
    retries = min(max_retries, 2)
    for attempt in range(retries + 1):
        response = await client.request(method, url, **kwargs)  # type: ignore[arg-type]
        if response.status_code == 429 or 500 <= response.status_code < 600:
            if attempt < retries:
                await asyncio.sleep(backoff_base_seconds * (2**attempt))
                continue
        return response
    raise RuntimeError("Unreachable retry state")


class ProspeoEmailProvider(EmailProvider):
    """Official Prospeo API provider calling POST https://api.prospeo.io/enrich-person."""

    name = "prospeo"
    endpoint = "https://api.prospeo.io/enrich-person"

    def __init__(
        self,
        api_key: str,
        timeout_seconds: float = 12.0,
        max_retries: int = 2,
        backoff_base_seconds: float = 0.5,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.max_retries = min(max_retries, 2)
        self.backoff_base_seconds = backoff_base_seconds
        self.transport = transport

    async def find_email(self, params: FindEmailInput) -> EmailLookupResult:
        data_payload: dict[str, str] = {"linkedin_url": params.linkedin_url}
        if params.first_name:
            data_payload["first_name"] = params.first_name
        if params.last_name:
            data_payload["last_name"] = params.last_name
        if params.company_domain:
            data_payload["company_website"] = params.company_domain

        headers = {"X-KEY": self.api_key, "Content-Type": "application/json"}
        body = {"only_verified_email": False, "data": data_payload}

        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self.transport,
        ) as client:
            response = await _request_with_retry(
                client,
                "POST",
                self.endpoint,
                self.max_retries,
                self.backoff_base_seconds,
                headers=headers,
                json=body,
            )

        if response.status_code == 404 or response.status_code >= 400:
            if response.status_code == 429 or response.status_code >= 500:
                raise RuntimeError(f"Prospeo transient HTTP {response.status_code}")
            return EmailLookupResult(
                email=None,
                status="not_found",
                confidence=None,
                provider="prospeo",
            )

        return map_prospeo_response(response.json())


class HunterEmailProvider(EmailProvider):
    """Official Hunter.io API v2 provider calling GET https://api.hunter.io/v2/email-finder."""

    name = "hunter"
    endpoint = "https://api.hunter.io/v2/email-finder"

    def __init__(
        self,
        api_key: str,
        timeout_seconds: float = 12.0,
        max_retries: int = 2,
        backoff_base_seconds: float = 0.5,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.max_retries = min(max_retries, 2)
        self.backoff_base_seconds = backoff_base_seconds
        self.transport = transport

    async def find_email(self, params: FindEmailInput) -> EmailLookupResult:
        handle = extract_linkedin_handle(params.linkedin_url)
        query: dict[str, str] = {"linkedin_handle": handle}
        if params.first_name:
            query["first_name"] = params.first_name
        if params.last_name:
            query["last_name"] = params.last_name
        if params.company_domain:
            query["domain"] = params.company_domain

        headers = {"X-API-KEY": self.api_key}
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self.transport,
        ) as client:
            response = await _request_with_retry(
                client,
                "GET",
                self.endpoint,
                self.max_retries,
                self.backoff_base_seconds,
                headers=headers,
                params=query,
            )

        if response.status_code == 404 or response.status_code >= 400:
            if response.status_code == 429 or response.status_code >= 500:
                raise RuntimeError(f"Hunter transient HTTP {response.status_code}")
            return EmailLookupResult(
                email=None,
                status="not_found",
                confidence=None,
                provider="hunter",
            )

        return map_hunter_response(response.json())


class HttpEmailProvider(EmailProvider):
    """Generic configurable HTTP email-finder client with bounded 429/5xx retries."""

    name = "http"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 12.0,
        max_retries: int = 2,
        backoff_base_seconds: float = 0.5,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.max_retries = min(max_retries, 2)
        self.backoff_base_seconds = backoff_base_seconds
        self.transport = transport

    async def find_email(self, params: FindEmailInput) -> EmailLookupResult:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        query: dict[str, str] = {"linkedin_url": params.linkedin_url}
        if params.first_name:
            query["first_name"] = params.first_name
        if params.last_name:
            query["last_name"] = params.last_name
        if params.company_domain:
            query["domain"] = params.company_domain

        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self.transport,
        ) as client:
            response = await _request_with_retry(
                client,
                "GET",
                self.base_url,
                self.max_retries,
                self.backoff_base_seconds,
                headers=headers,
                params=query,
            )

        if response.status_code == 404 or response.status_code >= 400:
            if response.status_code == 429 or response.status_code >= 500:
                raise RuntimeError(f"HTTP provider transient HTTP {response.status_code}")
            return EmailLookupResult(
                email=None,
                status="not_found",
                confidence=None,
                provider="http",
            )

        return map_email_response(response.json(), provider="http")


def build_email_provider(name: str) -> EmailProvider | None:
    """Construct a named EmailProvider if required credentials/config are present."""
    if name == "mock":
        return MockEmailProvider()
    if name == "manual":
        return ManualEmailProvider()
    if name == "prospeo":
        if not mcp_settings.PROSPEO_API_KEY:
            return None
        return ProspeoEmailProvider(
            api_key=mcp_settings.PROSPEO_API_KEY,
            timeout_seconds=mcp_settings.HTTP_TIMEOUT_SECONDS,
        )
    if name == "hunter":
        if not mcp_settings.HUNTER_API_KEY:
            return None
        return HunterEmailProvider(
            api_key=mcp_settings.HUNTER_API_KEY,
            timeout_seconds=mcp_settings.HTTP_TIMEOUT_SECONDS,
        )
    if name == "http":
        if not mcp_settings.EMAIL_API_BASE_URL or not mcp_settings.EMAIL_API_KEY:
            return None
        return HttpEmailProvider(
            base_url=mcp_settings.EMAIL_API_BASE_URL,
            api_key=mcp_settings.EMAIL_API_KEY,
            timeout_seconds=mcp_settings.HTTP_TIMEOUT_SECONDS,
        )
    return None


async def find_email_with_chain(
    params: FindEmailInput,
    provider_instances: dict[str, EmailProvider] | None = None,
    session_factory_fn: Callable[[], async_sessionmaker[AsyncSession]] | None = None,
) -> EmailLookupResult:
    """Resolve an email using cache first, then the configured EMAIL_PROVIDERS chain."""
    factory = (session_factory_fn or email_store.get_session_factory)()
    async with factory() as session:
        cached = await get_cached_lookup(session, params.linkedin_url)
        if cached is not None:
            return cached

    trail: list[ProviderTrailItem] = []
    best_person: PersonInfo | None = None
    month = current_utc_month()
    chain = mcp_settings.email_provider_chain

    for provider_name in chain:
        if provider_name == "manual":
            manual = (
                provider_instances.get("manual")
                if provider_instances
                else ManualEmailProvider()
            )
            if manual is None:
                manual = ManualEmailProvider()
            manual_result = await manual.find_email(params)
            trail.append(ProviderTrailItem(provider="manual", outcome="not_found"))
            return EmailLookupResult(
                email=None,
                status="manual",
                confidence=None,
                provider="manual",
                provider_trail=trail,
                from_cache=False,
                person=best_person,
                manual_lookup_url=manual_result.manual_lookup_url,
            )

        provider = (
            provider_instances.get(provider_name)
            if provider_instances is not None
            else build_email_provider(provider_name)
        )
        if provider is None:
            trail.append(ProviderTrailItem(provider=provider_name, outcome="skipped"))
            continue

        limit = mcp_settings.monthly_limit_for(provider_name)
        if limit is not None:
            async with factory() as session:
                used = await get_provider_credits_used(session, provider_name, month)
            if used >= limit:
                trail.append(ProviderTrailItem(provider=provider_name, outcome="limit_reached"))
                continue

        try:
            result = await provider.find_email(params)
        except Exception as exc:
            logger.warning(
                "Email provider '%s' failed with %s",
                provider_name,
                type(exc).__name__,
            )
            trail.append(ProviderTrailItem(provider=provider_name, outcome="error"))
            continue

        if result.person is not None and best_person is None:
            best_person = result.person

        hit = bool(result.email)
        async with factory() as session:
            await record_provider_usage(
                session,
                provider=provider_name,
                month=month,
                hit=hit,
                credits_per_hit=mcp_settings.credits_per_hit_for(provider_name),
            )

        if hit:
            trail.append(ProviderTrailItem(provider=provider_name, outcome="found"))
            final_result = EmailLookupResult(
                email=result.email,
                status=result.status,
                confidence=result.confidence,
                provider=provider_name,
                provider_trail=trail,
                from_cache=False,
                person=result.person or best_person,
                manual_lookup_url=None,
            )
            async with factory() as session:
                await save_cached_lookup(
                    session,
                    linkedin_url=params.linkedin_url,
                    result=final_result,
                    ttl_days=mcp_settings.EMAIL_CACHE_TTL_DAYS,
                )
            return final_result

        trail.append(ProviderTrailItem(provider=provider_name, outcome="not_found"))

    not_found_result = EmailLookupResult(
        email=None,
        status="not_found",
        confidence=None,
        provider=chain[-1] if chain else "none",
        provider_trail=trail,
        from_cache=False,
        person=best_person,
        manual_lookup_url=None,
    )
    if any(name != "manual" for name in chain):
        async with factory() as session:
            await save_cached_lookup(
                session,
                linkedin_url=params.linkedin_url,
                result=not_found_result,
                ttl_days=mcp_settings.NOT_FOUND_TTL_DAYS,
            )
    return not_found_result
