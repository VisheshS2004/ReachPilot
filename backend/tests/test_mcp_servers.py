"""In-process FastMCP client tests for profile, email chain/cache/credits, and mail MCP servers."""

import json
import logging
from collections.abc import AsyncGenerator
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base
from app.models.provider_usage import ProviderUsage
from mcp_servers import email_store
from mcp_servers.config import mcp_settings
from mcp_servers.email_mapping import map_email_response
from mcp_servers.email_provider import (
    FindEmailInput,
    HttpEmailProvider,
    HunterEmailProvider,
    ProspeoEmailProvider,
    find_email_with_chain,
)
from mcp_servers.email_server import mcp as email_mcp
from mcp_servers.hunter_mapping import map_hunter_response
from mcp_servers.mail_server import mcp as mail_mcp
from mcp_servers.profile_server import mcp as profile_mcp
from mcp_servers.prospeo_mapping import map_prospeo_response


def _parse_tool_json(result):
    assert not result.isError
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


@pytest.fixture
async def mcp_db_factory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    """Provide an isolated async SQLite DB for email cache and provider usage tests."""
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'mcp_test.db').as_posix()}"
    engine = create_async_engine(db_url, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(email_store, "get_session_factory", lambda: factory)
    yield factory

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def test_profile_server_manual_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_settings, "PROFILE_PROVIDER", "manual")
    async with create_connected_server_and_client_session(profile_mcp) as session:
        res = await session.call_tool(
            "get_profile",
            {"linkedin_url": "https://www.linkedin.com/in/jane-doe"},
        )
        data = _parse_tool_json(res)
        assert data["found"] is False
        assert data["source"] == "manual"
        assert data["reason"] == "no profile provider configured; use user-entered details"


async def test_profile_server_mock_and_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_settings, "PROFILE_PROVIDER", "mock")
    async with create_connected_server_and_client_session(profile_mcp) as session:
        tools = await session.list_tools()
        assert [t.name for t in tools.tools] == ["get_profile"]

        res = await session.call_tool(
            "get_profile",
            {"linkedin_url": "linkedin.com/in/Jane-Doe/?trk=abc"},
        )
        data = _parse_tool_json(res)
        assert data["found"] is True
        assert data["name"] == "Jane Doe"
        assert data["company_domain"] == "acmecloud.io"

        missing = await session.call_tool(
            "get_profile",
            {"linkedin_url": "https://www.linkedin.com/in/not-found-person"},
        )
        missing_data = _parse_tool_json(missing)
        assert missing_data["found"] is False
        assert missing_data["reason"]


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://example.com/in/jane-doe",
        "https://www.linkedin.com/company/acme",
        "https://www.linkedin.com/in/",
        "not-a-url",
    ],
)
async def test_profile_server_rejects_invalid_linkedin_url(
    bad_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mcp_settings, "PROFILE_PROVIDER", "mock")
    async with create_connected_server_and_client_session(profile_mcp) as session:
        res = await session.call_tool("get_profile", {"linkedin_url": bad_url})
        assert res.isError is True


async def test_email_server_mock_chain_and_credit_usage(
    mcp_db_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mcp_settings, "EMAIL_PROVIDERS", "mock")
    async with create_connected_server_and_client_session(email_mcp) as session:
        tools = await session.list_tools()
        assert {t.name for t in tools.tools} == {"find_email", "get_credit_usage"}

        verified = _parse_tool_json(
            await session.call_tool(
                "find_email",
                {
                    "linkedin_url": "https://www.linkedin.com/in/jane-doe",
                    "first_name": "Jane",
                    "last_name": "Doe",
                    "company_domain": "acmecloud.io",
                },
            )
        )
        assert verified["email"] == "jane.doe@acmecloud.io"
        assert verified["status"] == "verified"
        assert verified["provider"] == "mock"
        assert verified["from_cache"] is False
        assert verified["provider_trail"] == [{"provider": "mock", "outcome": "found"}]

        # Second identical lookup must hit cache and not spend another credit
        cached = _parse_tool_json(
            await session.call_tool(
                "find_email",
                {"linkedin_url": "https://www.linkedin.com/in/jane-doe/"},
            )
        )
        assert cached["email"] == "jane.doe@acmecloud.io"
        assert cached["from_cache"] is True

        risky = _parse_tool_json(
            await session.call_tool(
                "find_email",
                {
                    "linkedin_url": "https://www.linkedin.com/in/risky-lead",
                    "company_domain": "risky.example",
                },
            )
        )
        assert risky["status"] == "risky"

        missing = _parse_tool_json(
            await session.call_tool(
                "find_email",
                {"linkedin_url": "https://www.linkedin.com/in/notfound-lead"},
            )
        )
        assert missing["status"] == "not_found"
        assert missing["email"] is None

        usage_res = await session.call_tool("get_credit_usage", {})
        assert not usage_res.isError
        usage_items = [json.loads(c.text) for c in usage_res.content]
        by_provider = {item["provider"]: item for item in usage_items}
        assert by_provider["mock"]["used"] == 2  # verified + risky hits; cache & miss cost 0
        assert by_provider["prospeo"]["limit"] == mcp_settings.PROSPEO_MONTHLY_LIMIT
        assert by_provider["hunter"]["limit"] == mcp_settings.HUNTER_MONTHLY_LIMIT


async def test_email_chain_fallback_prospeo_to_hunter_and_cache(
    mcp_db_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mcp_settings, "EMAIL_PROVIDERS", "prospeo,hunter,manual")
    prospeo_calls = 0
    hunter_calls = 0

    def prospeo_handler(request: httpx.Request) -> httpx.Response:
        nonlocal prospeo_calls
        prospeo_calls += 1
        assert request.headers["X-KEY"] == "prospeo-secret"
        return httpx.Response(200, json={"error": False, "response": {"person": {}}})

    def hunter_handler(request: httpx.Request) -> httpx.Response:
        nonlocal hunter_calls
        hunter_calls += 1
        assert request.headers["X-API-KEY"] == "hunter-secret"
        assert request.url.params["linkedin_handle"] == "alex-rivera"
        return httpx.Response(
            200,
            json={
                "data": {
                    "first_name": "Alex",
                    "last_name": "Rivera",
                    "email": "alex@vectorworks.ai",
                    "score": 94,
                    "domain": "vectorworks.ai",
                    "accept_all": False,
                    "position": "Staff ML Engineer",
                    "company": "VectorWorks",
                    "verification": {"status": "valid"},
                }
            },
        )

    providers = {
        "prospeo": ProspeoEmailProvider(
            api_key="prospeo-secret",
            transport=httpx.MockTransport(prospeo_handler),
        ),
        "hunter": HunterEmailProvider(
            api_key="hunter-secret",
            transport=httpx.MockTransport(hunter_handler),
        ),
    }

    params = FindEmailInput(linkedin_url="https://www.linkedin.com/in/alex-rivera")
    res1 = await find_email_with_chain(params, provider_instances=providers)
    assert res1.email == "alex@vectorworks.ai"
    assert res1.status == "verified"
    assert res1.provider == "hunter"
    assert res1.from_cache is False
    assert [(t.provider, t.outcome) for t in res1.provider_trail] == [
        ("prospeo", "not_found"),
        ("hunter", "found"),
    ]
    assert prospeo_calls == 1
    assert hunter_calls == 1

    # Second call must come from cache without hitting Prospeo or Hunter HTTP endpoints
    res2 = await find_email_with_chain(params, provider_instances=providers)
    assert res2.from_cache is True
    assert res2.email == "alex@vectorworks.ai"
    assert prospeo_calls == 1
    assert hunter_calls == 1


async def test_email_chain_skips_provider_at_monthly_limit(
    mcp_db_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mcp_settings, "EMAIL_PROVIDERS", "prospeo,hunter")
    monkeypatch.setattr(mcp_settings, "PROSPEO_MONTHLY_LIMIT", 100)

    month = email_store.current_utc_month()
    async with mcp_db_factory() as session:
        session.add(
            ProviderUsage(
                provider="prospeo",
                month=month,
                lookups=100,
                hits=100,
                credits_used=100,
            )
        )
        await session.commit()

    prospeo_called = False

    def prospeo_handler(request: httpx.Request) -> httpx.Response:
        nonlocal prospeo_called
        prospeo_called = True
        return httpx.Response(500)

    def hunter_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "email": "jane@acme.com",
                    "score": 80,
                    "accept_all": True,
                    "verification": {"status": "accept_all"},
                }
            },
        )

    providers = {
        "prospeo": ProspeoEmailProvider(
            api_key="p-key",
            transport=httpx.MockTransport(prospeo_handler),
        ),
        "hunter": HunterEmailProvider(
            api_key="h-key",
            transport=httpx.MockTransport(hunter_handler),
        ),
    }

    res = await find_email_with_chain(
        FindEmailInput(linkedin_url="https://www.linkedin.com/in/jane-smith"),
        provider_instances=providers,
    )
    assert prospeo_called is False
    assert res.email == "jane@acme.com"
    assert res.status == "risky"
    assert [(t.provider, t.outcome) for t in res.provider_trail] == [
        ("prospeo", "limit_reached"),
        ("hunter", "found"),
    ]


async def test_manual_provider_builds_encoded_link_and_never_calls_mailmeteor(
    mcp_db_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mcp_settings, "EMAIL_PROVIDERS", "manual")
    outbound_urls: list[str] = []

    async def spy_request(self, method: str, url: str, **kwargs):  # type: ignore[no-untyped-def]
        outbound_urls.append(str(url))
        raise AssertionError(f"Unexpected outbound HTTP request to {url}")

    monkeypatch.setattr(httpx.AsyncClient, "request", spy_request)

    raw_url = "https://www.linkedin.com/in/jane-doe/?trk=123"
    expected_norm = "https://www.linkedin.com/in/jane-doe"
    encoded_url = quote(expected_norm, safe="")
    expected_link = (
        f"https://mailmeteor.com/tools/linkedin-email-finder?linkedin-url={encoded_url}"
    )

    async with create_connected_server_and_client_session(email_mcp) as session:
        res = _parse_tool_json(
            await session.call_tool("find_email", {"linkedin_url": raw_url})
        )
        assert res["status"] == "manual"
        assert res["email"] is None
        assert res["provider"] == "manual"
        assert res["manual_lookup_url"] == expected_link
        assert not any("mailmeteor.com" in u for u in outbound_urls)
        assert outbound_urls == []


def test_status_mapping_tables() -> None:
    prospeo_valid = map_prospeo_response(
        {
            "error": False,
            "response": {
                "person": {
                    "full_name": "Jane Doe",
                    "email": "jane@acme.com",
                    "email_status": "VALID",
                    "confidence_score": 0.96,
                    "current_job_title": "CTO",
                },
                "company": {"name": "Acme", "website": "https://www.acme.com/"},
            },
        }
    )
    assert prospeo_valid.status == "verified"
    assert prospeo_valid.person is not None
    assert prospeo_valid.person.company_domain == "acme.com"

    prospeo_catch_all = map_prospeo_response(
        {
            "error": False,
            "response": {"person": {"email": "jane@acme.com", "email_status": "CATCH_ALL"}},
        }
    )
    assert prospeo_catch_all.status == "risky"

    hunter_unknown = map_hunter_response(
        {
            "data": {
                "email": "jane@acme.com",
                "score": 65,
                "accept_all": False,
                "verification": {"status": "unknown"},
            }
        }
    )
    assert hunter_unknown.status == "risky"
    assert hunter_unknown.confidence == 0.65

    generic_risky = map_email_response({"email": "a@b.com", "status": "unknown"})
    assert generic_risky.status == "risky"


async def test_email_providers_retry_429_and_never_log_secrets(
    mcp_db_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, json={"error": "rate limited"})
        if attempts == 2:
            return httpx.Response(503, json={"error": "unavailable"})
        return httpx.Response(
            200,
            json={"email": "jane.doe@acme.com", "status": "verified", "confidence": 92},
        )

    http_provider = HttpEmailProvider(
        base_url="https://api.example.com/email",
        api_key="super-secret-http-key",
        backoff_base_seconds=0.001,
        transport=httpx.MockTransport(handler),
    )
    res = await http_provider.find_email(
        FindEmailInput(
            linkedin_url="https://www.linkedin.com/in/jane-doe",
            first_name="Jane",
            last_name="Doe",
            company_domain="acme.com",
        )
    )
    assert attempts == 3
    assert res.email == "jane.doe@acme.com"
    assert res.status == "verified"

    # Simulate an exception during chain execution and verify secrets never leak to logs
    monkeypatch.setattr(mcp_settings, "EMAIL_PROVIDERS", "prospeo,hunter")

    def boom_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection failed", request=request)

    failing_prospeo = ProspeoEmailProvider(
        api_key="TOP_SECRET_PROSPEO_KEY_XYZ",
        backoff_base_seconds=0.001,
        transport=httpx.MockTransport(boom_handler),
    )
    failing_hunter = HunterEmailProvider(
        api_key="TOP_SECRET_HUNTER_KEY_XYZ",
        backoff_base_seconds=0.001,
        transport=httpx.MockTransport(boom_handler),
    )
    await find_email_with_chain(
        FindEmailInput(linkedin_url="https://www.linkedin.com/in/secret-check"),
        provider_instances={"prospeo": failing_prospeo, "hunter": failing_hunter},
    )
    assert "TOP_SECRET_PROSPEO_KEY_XYZ" not in caplog.text
    assert "TOP_SECRET_HUNTER_KEY_XYZ" not in caplog.text
    assert "super-secret-http-key" not in caplog.text


async def test_mail_server_create_draft_with_attachment_and_send_guard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage_dir = tmp_path / "storage"
    outbox_dir = tmp_path / "outbox"
    storage_dir.mkdir(parents=True)
    resume_file = storage_dir / "user1" / "resume.pdf"
    resume_file.parent.mkdir(parents=True)
    resume_file.write_bytes(b"%PDF-1.4 fake resume bytes")

    monkeypatch.setattr(mcp_settings, "MAIL_PROVIDER", "mock")
    monkeypatch.setattr(mcp_settings, "STORAGE_DIR", storage_dir)
    monkeypatch.setattr(mcp_settings, "OUTBOX_DIR", outbox_dir)
    monkeypatch.setattr(mcp_settings, "ALLOW_SEND", False)

    async with create_connected_server_and_client_session(mail_mcp) as session:
        tools = await session.list_tools()
        assert {t.name for t in tools.tools} == {"create_draft", "send_draft"}

        draft_res = await session.call_tool(
            "create_draft",
            {
                "to": "jane.doe@acmecloud.io",
                "subject": "Backend Role",
                "body": "Hello Jane, please find my resume attached.",
                "attachment_paths": ["user1/resume.pdf"],
            },
        )
        draft = _parse_tool_json(draft_res)
        assert draft["status"] == "draft"
        assert draft["attachments"] == ["resume.pdf"]
        eml_path = Path(str(draft["file_path"]))
        assert eml_path.is_file()
        assert "resume.pdf" in eml_path.read_text(encoding="utf-8", errors="ignore")

        blocked = await session.call_tool("send_draft", {"draft_id": draft["draft_id"]})
        assert blocked.isError is True

        monkeypatch.setattr(mcp_settings, "ALLOW_SEND", True)
        sent = _parse_tool_json(
            await session.call_tool("send_draft", {"draft_id": draft["draft_id"]})
        )
        assert sent["status"] == "sent"


async def test_mail_server_rejects_path_traversal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage_dir = tmp_path / "storage"
    outbox_dir = tmp_path / "outbox"
    storage_dir.mkdir(parents=True)
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("top-secret", encoding="utf-8")

    monkeypatch.setattr(mcp_settings, "MAIL_PROVIDER", "mock")
    monkeypatch.setattr(mcp_settings, "STORAGE_DIR", storage_dir)
    monkeypatch.setattr(mcp_settings, "OUTBOX_DIR", outbox_dir)

    async with create_connected_server_and_client_session(mail_mcp) as session:
        rel_traversal = await session.call_tool(
            "create_draft",
            {
                "to": "attacker@example.com",
                "subject": "Leak",
                "body": "Attempt",
                "attachment_paths": ["../secret.txt"],
            },
        )
        assert rel_traversal.isError is True

        abs_traversal = await session.call_tool(
            "create_draft",
            {
                "to": "attacker@example.com",
                "subject": "Leak",
                "body": "Attempt",
                "attachment_paths": [str(secret_file)],
            },
        )
        assert abs_traversal.isError is True
