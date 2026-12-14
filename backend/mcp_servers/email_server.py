"""FastMCP streamable-HTTP server exposing find_email (chain/cache) and get_credit_usage."""

from typing import Annotated

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from mcp_servers.config import mcp_settings
from mcp_servers.email_mapping import CreditUsageItem, EmailLookupResult
from mcp_servers.email_provider import FindEmailInput, find_email_with_chain
from mcp_servers.email_store import list_credit_usage

mcp = FastMCP(
    name="email-mcp-server",
    instructions=(
        "Finds and verifies work email addresses using an ordered provider chain, "
        "lookup cache, and monthly credit tracking."
    ),
    host=mcp_settings.MCP_HOST,
    port=mcp_settings.EMAIL_MCP_PORT,
)


@mcp.tool(
    description=(
        "Find and verify a person's work email given their LinkedIn /in/ URL and optional "
        "first_name, last_name, and company_domain. Checks cache first, then runs the "
        "configured EMAIL_PROVIDERS chain while respecting monthly credit caps."
    )
)
async def find_email(
    linkedin_url: Annotated[
        str,
        Field(description="LinkedIn profile URL (linkedin.com/in/<slug>)."),
    ],
    first_name: Annotated[
        str | None,
        Field(description="Optional recipient first name."),
    ] = None,
    last_name: Annotated[
        str | None,
        Field(description="Optional recipient last name."),
    ] = None,
    company_domain: Annotated[
        str | None,
        Field(description="Optional company domain, e.g. acme.com."),
    ] = None,
) -> EmailLookupResult:
    """Validate input fields and execute cached email lookup chain."""
    params = FindEmailInput(
        linkedin_url=linkedin_url,
        first_name=first_name,
        last_name=last_name,
        company_domain=company_domain,
    )
    return await find_email_with_chain(params)


@mcp.tool(
    description=(
        "Return current UTC month credit usage ({provider, month, used, limit, remaining}) "
        "for tracked email providers."
    )
)
async def get_credit_usage() -> list[CreditUsageItem]:
    """Return monthly credit usage counters from the provider_usage table."""
    return await list_credit_usage()


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
