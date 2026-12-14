"""FastMCP streamable-HTTP server exposing the LinkedIn profile enrichment tool."""

from typing import Annotated

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from mcp_servers.config import mcp_settings
from mcp_servers.profile_mapping import ProfileResult
from mcp_servers.profile_provider import GetProfileInput, get_profile_provider

mcp = FastMCP(
    name="profile-mcp-server",
    instructions="Enriches LinkedIn /in/ profile URLs via a licensed provider or mock store.",
    host=mcp_settings.MCP_HOST,
    port=mcp_settings.PROFILE_MCP_PORT,
)


@mcp.tool(
    description=(
        "Look up a person's public professional profile from a LinkedIn /in/ URL. "
        "Normalizes linkedin.com/in/... URLs and returns structured profile fields "
        "(name, headline, title, company, company_domain, location, about, recent_posts). "
        "If not found, returns found=false with a reason."
    )
)
async def get_profile(
    linkedin_url: Annotated[
        str,
        Field(description="LinkedIn profile URL (must be a linkedin.com/in/<slug> URL)."),
    ],
) -> ProfileResult:
    """Validate the LinkedIn URL and fetch profile data from the active provider."""
    validated = GetProfileInput(linkedin_url=linkedin_url)
    provider = get_profile_provider()
    return await provider.get_profile(validated.linkedin_url)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
